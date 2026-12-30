using System;
using System.Collections.Generic;
using System.IO;
using System.Threading;
using System.Threading.Tasks;
using CaughtOnDash.Worker.Models;

namespace CaughtOnDash.Worker.Services
{
    public class WorkerLoopService
    {
        private readonly WorkerApiClient _apiClient;
        private readonly IAnalyzer _analyzer;
        private readonly LocalVideoStorageService _storageService;
        private readonly WorkerConfig _config;
        private readonly VisitorCopyService? _copyService;

        private CancellationTokenSource? _cancellationTokenSource;
        private bool _isRunning;
        private Guid? _currentJobId;
        private TaskCompletionSource<bool>? _stopTcs;
        private volatile string _currentStage = "";
        // Whether the last heartbeat failed, so a broken connection logs once
        // rather than every ten seconds for as long as it stays broken.
        private volatile bool _heartbeatFailing;
        private volatile int _currentProgress;

        // Backend progress reporting is throttled to these bounds. See ReportProgress.
        private const int ProgressReportStepPercent = 10;
        private static readonly TimeSpan ProgressReportInterval = TimeSpan.FromSeconds(5);
        private string _lastSentStage = "";
        private int _lastSentProgress = -1;
        private DateTime _lastSentAt = DateTime.MinValue;

        // Set once the backend has been asked to finish a job. Progress
        // delivered through Progress<T> arrives asynchronously, so the
        // analyzer's last reports -- uploading_results at 90 and 95 -- can land
        // after CompleteJob has already returned. The progress endpoint
        // rightly refuses a completed job, which logged three
        // "Cannot update job in state: complete" errors on every successful
        // run. Those are the kind of routine errors that train you to ignore
        // the log, which is how a real failure hid here once before.
        private volatile bool _jobFinishing;

        public event Action<WorkerLoopEvent>? OnStatusUpdate;

        public WorkerLoopService(WorkerConfig config, WorkerApiClient apiClient, IAnalyzer analyzer, LocalVideoStorageService storageService, VisitorCopyService? copyService = null)
        {
            _config = config;
            _copyService = copyService;
            _apiClient = apiClient;
            _analyzer = analyzer;
            _storageService = storageService;
            _isRunning = false;
        }

        public bool IsRunning => _isRunning;
        public Guid? CurrentJobId => _currentJobId;

        public async Task StartAsync()
        {
            if (_isRunning)
            {
                Logger.Log("Worker already running");
                return;
            }

            _isRunning = true;
            _cancellationTokenSource = new CancellationTokenSource();
            _stopTcs = new TaskCompletionSource<bool>();

            // No log line: WorkerSession brackets this with "Connecting..." and
            // the heartbeat socket announces itself. This used to print twice --
            // once here and once from the Message below, which WorkerSession logs
            // for any event carrying one.
            OnStatusUpdate?.Invoke(new WorkerLoopEvent { Status = "idle" });

            await MainLoop(_cancellationTokenSource.Token);
        }

        public async Task StopAsync()
        {
            if (!_isRunning)
            {
                return;
            }

            _cancellationTokenSource?.Cancel();
            
            if (_stopTcs != null)
            {
                await _stopTcs.Task;
            }

            _isRunning = false;
            _currentJobId = null;
            // Likewise: WorkerSession logs "Disconnected" once this returns.
            OnStatusUpdate?.Invoke(new WorkerLoopEvent { Status = "stopped" });
        }

        public async Task CancelCurrentJobAsync()
        {
            if (!_currentJobId.HasValue)
            {
                Logger.Log("No job to cancel", Logger.LogLevel.Warning);
                return;
            }

            Logger.Log($"Cancelling job {_currentJobId}...");
            var reason = "Cancelled by user";
            await _apiClient.CancelJob(_currentJobId.Value, _config.WorkerId, reason, _cancellationTokenSource?.Token ?? CancellationToken.None);
            _currentJobId = null;
        }

        private async Task MainLoop(CancellationToken cancellationToken)
        {
            try
            {
                // Heartbeat timer
                var heartbeatTask = HeartbeatLoop(cancellationToken);
                
                // Job polling loop
                var jobLoopTask = JobProcessingLoop(cancellationToken);

                // Copies for visitors: independent of jobs, and never throws.
                var copyLoopTask = _copyService?.RunAsync(cancellationToken) ?? Task.CompletedTask;

                await Task.WhenAll(heartbeatTask, jobLoopTask, copyLoopTask);
            }
            catch (OperationCanceledException)
            {
                Logger.Log("Worker main loop cancelled");
            }
            catch (Exception ex)
            {
                Logger.Log($"Worker main loop error: {ex.Message}", Logger.LogLevel.Error);
                OnStatusUpdate?.Invoke(new WorkerLoopEvent { Status = "error", Message = $"Error: {ex.Message}" });
            }
            finally
            {
                _stopTcs?.TrySetResult(true);
            }
        }

        private async Task HeartbeatLoop(CancellationToken cancellationToken)
        {
            // Held open across beats: the connection is the liveness signal, so
            // the backend learns this worker died when the socket closes rather
            // than after the stale window. Purely an optimisation -- every send
            // that fails falls through to the HTTP POST below.
            using var channel = new HeartbeatChannel(_config.BackendUrl, _config.ApiToken);

            try
            {
                while (!cancellationToken.IsCancellationRequested)
                {
                    try
                    {
                        // Report the stage and progress the job is actually at, not a
                        // fixed guess. These are set by ReportProgress as work moves.
                        var status = _currentJobId.HasValue ? "processing" : "idle";
                        var stage = _currentJobId.HasValue ? _currentStage : "";
                        var progress = _currentJobId.HasValue ? _currentProgress : 0;

                        var delivered = await channel.TrySendAsync(
                            _config.WorkerId,
                            status,
                            _currentJobId?.ToString(),
                            stage,
                            progress,
                            cancellationToken
                        );

                        var transport = delivered ? "socket" : "http";

                        if (!delivered)
                        {
                            delivered = await _apiClient.SendHeartbeat(
                                _config.WorkerId,
                                _config.WorkerName,
                                status,
                                _currentJobId?.ToString(),
                                stage,
                                progress,
                                cancellationToken
                            );
                        }

                        // A heartbeat is a state, not an event, so it is reported as
                        // one: the UI shows a coloured dot rather than two log lines
                        // every ten seconds. Only a failure is worth a log entry,
                        // and only the first of a run of them.
                        if (delivered)
                        {
                            if (_heartbeatFailing)
                            {
                                Logger.Log($"Heartbeat recovered via {transport}");
                            }
                            _heartbeatFailing = false;
                            OnStatusUpdate?.Invoke(new WorkerLoopEvent { Status = "heartbeat", HeartbeatOk = true });
                        }
                        else
                        {
                            // Do not report success on a rejected heartbeat -- that is what
                            // hid the backend rejecting every worker POST. Reaching here
                            // means both transports failed, not just the socket.
                            if (!_heartbeatFailing)
                            {
                                Logger.Log("Heartbeat rejected by backend", Logger.LogLevel.Error);
                            }
                            _heartbeatFailing = true;
                            OnStatusUpdate?.Invoke(new WorkerLoopEvent { Status = "heartbeat", HeartbeatOk = false });
                        }

                        await Task.Delay(10000, cancellationToken); // 10 seconds
                    }
                    catch (OperationCanceledException)
                    {
                        break;
                    }
                    catch (Exception ex)
                    {
                        Logger.Log($"Heartbeat error: {ex.Message}", Logger.LogLevel.Error);
                        await Task.Delay(5000, cancellationToken);
                    }
                }
            }
            finally
            {
                // Say goodbye so the backend marks this worker offline now
                // rather than inferring it from silence two minutes later.
                await channel.CloseAsync();
            }
        }

        private async Task JobProcessingLoop(CancellationToken cancellationToken)
        {
            // Once per start, before the first poll: a host that cannot run the
            // video risk model takes no jobs unless its owner allows it. The
            // heartbeat loop runs on regardless, so the worker still shows online.
            // Only cancellation leaves this block early: an exception here would
            // end MainLoop's WhenAll and take the heartbeats down with it.
            RiskCheck check;
            try
            {
                check = await _analyzer.CheckRiskModelAsync(cancellationToken);
            }
            catch (OperationCanceledException)
            {
                return;
            }
            catch (Exception ex)
            {
                check = new RiskCheck(false, ex.Message);
            }

            if (!RiskGate.ShouldTakeJobs(_config.RequireRiskModel, check))
            {
                var message = "Not taking jobs: video risk model unavailable (" + check.Reason +
                    "). Set RequireRiskModel to false to analyze without it.";
                Logger.Log(message, Logger.LogLevel.Warning);
                OnStatusUpdate?.Invoke(new WorkerLoopEvent { Status = "risk_model_unavailable", Message = message });
                try
                {
                    await Task.Delay(Timeout.Infinite, cancellationToken);
                }
                catch (OperationCanceledException)
                {
                }
                return;
            }

            if (!check.Available)
            {
                var warning = "Video risk model unavailable (" + check.Reason +
                    "); RequireRiskModel is off, so jobs are analyzed without it.";
                Logger.Log(warning, Logger.LogLevel.Warning);
                OnStatusUpdate?.Invoke(new WorkerLoopEvent { Status = "idle", Message = warning });
            }

            while (!cancellationToken.IsCancellationRequested)
            {
                try
                {
                    if (_currentJobId.HasValue)
                    {
                        // Already processing a job
                        await Task.Delay(1000, cancellationToken);
                        continue;
                    }

                    // Poll for next job
                    var job = await _apiClient.GetNextPendingJob(cancellationToken);
                    if (job == null)
                    {
                        await Task.Delay(15000, cancellationToken); // 15 seconds
                        continue;
                    }

                    Logger.Log($"Found pending job: {job.JobId} - {job.Title}");
                    OnStatusUpdate?.Invoke(new WorkerLoopEvent { Status = "job_found", Message = $"Found job: {job.Title}" });

                    // Try to claim the job
                    var claimed = await _apiClient.ClaimJob(job.JobId, _config.WorkerId, _config.WorkerName, cancellationToken);
                    if (!claimed)
                    {
                        // Back off before retrying: another worker may hold the job,
                        // and retrying immediately spins the loop against the server.
                        Logger.Log($"Failed to claim job {job.JobId}");
                        OnStatusUpdate?.Invoke(new WorkerLoopEvent { Status = "claim_failed" });
                        await Task.Delay(5000, cancellationToken);
                        continue;
                    }

                    _currentJobId = job.JobId;
                    OnStatusUpdate?.Invoke(new WorkerLoopEvent { Status = "processing", JobId = job.JobId, JobTitle = job.Title });

                    // Process the job
                    await ProcessJob(job, cancellationToken);

                    _currentJobId = null;
                    OnStatusUpdate?.Invoke(new WorkerLoopEvent { Status = "idle" });
                }
                catch (OperationCanceledException)
                {
                    break;
                }
                catch (Exception ex)
                {
                    Logger.Log($"Job processing loop error: {ex.Message}", Logger.LogLevel.Error);
                    OnStatusUpdate?.Invoke(new WorkerLoopEvent { Status = "error", Message = ex.Message });
                    _currentJobId = null;
                    await Task.Delay(5000, cancellationToken);
                }
            }
        }

        private async Task ProcessJob(JobDto job, CancellationToken cancellationToken)
        {
            // Set before the download so the finally block cleans up a partial
            // file if the download is cancelled or fails part-way through.
            var downloadedPath = _storageService.GetVideoPath(job.VideoId);
            var artifactDirectory = _storageService.GetArtifactDirectory(job.VideoId);
            var photoDirectory = _storageService.GetPhotoDirectory(job.VideoId);
            var stage = "downloading";
            ResetProgressThrottle();
            _jobFinishing = false;

            try
            {
                var progress = new Progress<(string stage, int progressValue)>(report =>
                    ReportProgress(job, report.stage, report.progressValue, cancellationToken));

                ReportProgress(job, stage, 0, cancellationToken);
                var sourceSha256 = await _apiClient.DownloadVideo(
                    job.VideoUrl,
                    downloadedPath,
                    new Progress<int>(percent => ReportProgress(job, "downloading", percent, cancellationToken)),
                    cancellationToken);

                stage = "analyzing";
                // Cleared first: an earlier run of the same video may have died
                // before its cleanup, and its images must not be sent as this run's.
                _storageService.CleanupDirectory(artifactDirectory);
                var photos = await DownloadPhotos(job, photoDirectory, cancellationToken);
                var result = await _analyzer.AnalyzeAsync(
                    downloadedPath, artifactDirectory, progress, cancellationToken, photos);

                stage = "uploading_results";
                ReportProgress(job, stage, 92, cancellationToken);
                await UploadArtifacts(job, result, artifactDirectory, cancellationToken);
                ReportProgress(job, stage, 95, cancellationToken);

                // From here the job's progress is the backend's to record.
                // Anything still queued in Progress<T> is stale by definition.
                _jobFinishing = true;

                var success = await _apiClient.CompleteJob(
                    job.JobId, _config.WorkerId, result, sourceSha256, cancellationToken);
                if (success)
                {
                    // Close the bar out locally. Deliberately not sent to the
                    // backend: complete_job already recorded 100, and the
                    // progress endpoint rejects a job that is already complete,
                    // so reporting it would log an error on every success.
                    stage = "complete";
                    ReportProgress(job, stage, 100, cancellationToken, notifyBackend: false);
                }
                else
                {
                    await _apiClient.FailJob(job.JobId, _config.WorkerId, "Failed to submit analysis results", stage, cancellationToken);
                }
            }
            catch (OperationCanceledException)
            {
                Logger.Log($"Job {job.JobId} processing cancelled by user");
                // Cancellation token is already tripped, so report on a fresh one
                // or the cancel call itself is cancelled before it is sent.
                await _apiClient.CancelJob(job.JobId, _config.WorkerId, "User cancelled processing", CancellationToken.None);
            }
            catch (Exception ex)
            {
                Logger.Log($"Job {job.JobId} processing failed: {ex.Message}", Logger.LogLevel.Error);
                await _apiClient.FailJob(job.JobId, _config.WorkerId, ex.Message, stage, cancellationToken);
            }
            finally
            {
                _storageService.CleanupVideoFile(downloadedPath);
                _storageService.CleanupDirectory(artifactDirectory);
                _storageService.CleanupDirectory(photoDirectory);
            }
        }

        /// <summary>
        /// Fetch the owner's photos for this job, keeping only those whose bytes
        /// match the fingerprint taken at upload. A photo that fails either way is
        /// logged and left out: the video's analysis does not depend on it.
        /// </summary>
        private async Task<Dictionary<string, string>> DownloadPhotos(
            JobDto job, string photoDirectory, CancellationToken cancellationToken)
        {
            var photos = new Dictionary<string, string>();
            if (job.Photos.Count == 0)
            {
                return photos;
            }

            _storageService.CleanupDirectory(photoDirectory);
            foreach (var photo in job.Photos)
            {
                if (!Guid.TryParse(photo.ArtifactId, out var id))
                {
                    continue;
                }
                var path = Path.Combine(photoDirectory, id + PhotoExtension(photo.ContentType));
                try
                {
                    var sha256 = await _apiClient.DownloadVideo(photo.Url, path, null, cancellationToken);
                    if (!string.Equals(sha256, photo.Sha256, StringComparison.OrdinalIgnoreCase))
                    {
                        Logger.Log($"Photo {id} does not match its upload fingerprint; not reading it", Logger.LogLevel.Warning);
                        continue;
                    }
                    photos[id.ToString()] = path;
                }
                catch (OperationCanceledException)
                {
                    throw;
                }
                catch (Exception ex)
                {
                    Logger.Log($"Photo {id} could not be downloaded: {ex.Message}", Logger.LogLevel.Warning);
                }
            }
            Logger.Log($"Downloaded {photos.Count} of {job.Photos.Count} report photo(s)");
            return photos;
        }

        private static string PhotoExtension(string contentType) => contentType switch
        {
            "image/heic" => ".heic",
            "image/png" => ".png",
            _ => ".jpg",
        };

        /// <summary>
        /// Upload the analyzer's evidence images before completing the job, so
        /// the report is whole by the time the video shows as done. A failed
        /// image is logged and skipped: the analysis itself is still good.
        /// </summary>
        private async Task UploadArtifacts(
            JobDto job, AnalysisResult result, string artifactDirectory, CancellationToken cancellationToken)
        {
            if (result.Artifacts.Count == 0)
            {
                return;
            }

            var version = result.Metadata.TryGetValue("analyzer_version", out var value) ? value?.ToString() ?? "" : "";
            var uploaded = 0;
            foreach (var artifact in result.Artifacts)
            {
                if (!ArtifactUploads.IsInsideDirectory(artifactDirectory, artifact.Path))
                {
                    Logger.Log($"Refusing to upload {artifact.Path}: outside the job's output directory", Logger.LogLevel.Warning);
                    continue;
                }
                if (!File.Exists(artifact.Path) || new FileInfo(artifact.Path).Length > ArtifactUploads.MaxBytes)
                {
                    Logger.Log($"Skipping artifact {artifact.Path}: missing or over {ArtifactUploads.MaxBytes:N0} bytes", Logger.LogLevel.Warning);
                    continue;
                }
                if (await _apiClient.UploadArtifact(job.JobId, _config.WorkerId, artifact, version, cancellationToken))
                {
                    uploaded++;
                }
            }
            Logger.Log($"Uploaded {uploaded} of {result.Artifacts.Count} evidence image(s)");
        }

        /// <summary>
        /// Push progress to the UI, the backend, and the heartbeat.
        /// </summary>
        /// <remarks>
        /// The UI is updated on every report -- it is local and free. The backend
        /// call is throttled, because a fast download emits a report per percent
        /// and each one costs an HTTP request and a row-locking transaction. Left
        /// unthrottled this produced ~77 writes in under a second and SQLite
        /// answered "database is locked".
        ///
        /// The call is fire-and-forget: a dropped progress update must not fail
        /// the job, and blocking analysis on it would be worse than losing one.
        /// </remarks>
        private void ReportProgress(
            JobDto job, string stage, int percent, CancellationToken cancellationToken,
            bool notifyBackend = true)
        {
            var stageChanged = _currentStage != stage;
            _currentStage = stage;
            _currentProgress = percent;

            // Only stage changes reach the activity log. Logging every percent
            // put ~117 lines per job into it -- 3,464 lines for an 18-job batch,
            // of which about 180 were worth reading. The live percentage belongs
            // on the progress bar, which is fed by the event below and updates
            // in place instead of scrolling the interesting lines away.
            if (stageChanged)
            {
                Logger.Log($"[{job.Title}] {stage}");
            }

            OnStatusUpdate?.Invoke(new WorkerLoopEvent
            {
                Status = "processing",
                // No Message: WorkerSession logs any Message it receives, and
                // "Processing: {stage}" duplicated the line above without the
                // title or the percentage. It was half of all log volume.
                JobId = job.JobId,
                JobTitle = job.Title,
                Progress = percent,
                Stage = stage
            });

            if (notifyBackend && !_jobFinishing && ShouldSendProgress(stage, percent))
            {
                _lastSentStage = stage;
                _lastSentProgress = percent;
                _lastSentAt = DateTime.UtcNow;
                _ = _apiClient.UpdateJobProgress(job.JobId, _config.WorkerId, stage, percent, cancellationToken);
            }
        }

        private bool ShouldSendProgress(string stage, int percent)
        {
            // Always report a stage change or the end of one: those are the
            // transitions a watching user actually cares about.
            if (stage != _lastSentStage || percent >= 100 || percent == 0)
            {
                return true;
            }

            if (percent - _lastSentProgress >= ProgressReportStepPercent)
            {
                return true;
            }

            // A slow analysis can sit on the same percentage for a long time;
            // a periodic update keeps the job visibly alive.
            return DateTime.UtcNow - _lastSentAt >= ProgressReportInterval;
        }

        private void ResetProgressThrottle()
        {
            _lastSentStage = "";
            _lastSentProgress = -1;
            _lastSentAt = DateTime.MinValue;
        }
    }

    public class WorkerLoopEvent
    {
        public string Status { get; set; } = "";
        public string Message { get; set; } = "";
        public Guid? JobId { get; set; }
        public string? JobTitle { get; set; }
        public int Progress { get; set; }
        public string? Stage { get; set; }
        /// <summary>Whether the last heartbeat reached the backend, for the
        /// connection indicator. Null on events that say nothing about it.</summary>
        public bool? HeartbeatOk { get; set; }
    }
}
