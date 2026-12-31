using System;
using System.Collections.Generic;
using System.IO;
using System.Globalization;
using System.Linq;
using System.Net.Http;
using System.Net.Http.Headers;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Threading;
using System.Threading.Tasks;
using CaughtOnDash.Worker.Models;
using Newtonsoft.Json;

namespace CaughtOnDash.Worker.Services
{
    public class WorkerApiClient
    {
        private readonly HttpClient _httpClient;
        private string _backendUrl = "";
        private string _apiToken = "";
        private readonly Backoff _backoff = new();

        /// <summary>Attempts per request when the backend is throttling, before giving up.</summary>
        private const int ThrottledAttempts = 4;

        public WorkerApiClient(HttpClient? httpClient = null)
        {
            _httpClient = httpClient ?? new HttpClient();
        }

        public void Initialize(string backendUrl, string apiToken)
        {
            _backendUrl = backendUrl.TrimEnd('/');
            _apiToken = apiToken;
            Logger.Log($"API Client initialized with backend: {_backendUrl}");
        }

        private string GetAuthorizationHeader()
        {
            return $"Bearer {_apiToken}";
        }

        private async Task<T?> SendRequest<T>(
            string method, string endpoint, object? body = null, CancellationToken cancellationToken = default,
            Func<string, bool>? isExpected = null)
        {
            try
            {
                var url = $"{_backendUrl}{endpoint}";
                for (var attempt = 1; ; attempt++)
                {
                    await WaitOutBackoff(cancellationToken);

                    using var request = new HttpRequestMessage(new HttpMethod(method), url);
                    request.Headers.Add("Authorization", GetAuthorizationHeader());
                    if (body != null)
                    {
                        var json = JsonConvert.SerializeObject(body);
                        request.Content = new StringContent(json, Encoding.UTF8, "application/json");
                    }

                    using var response = await _httpClient.SendAsync(request, cancellationToken);
                    var content = await response.Content.ReadAsStringAsync(cancellationToken);

                    if (Backoff.IsThrottle(response.StatusCode))
                    {
                        // Wait and retry rather than report failure: a completed
                        // job must not be marked failed because the server was
                        // briefly overloaded when the worker said so.
                        var delay = _backoff.OnThrottled(
                            Backoff.ParseRetryAfter(response.Headers.RetryAfter, DateTimeOffset.UtcNow), DateTimeOffset.UtcNow);
                        if (attempt >= ThrottledAttempts)
                        {
                            Logger.Log($"Backend still throttling ({(int)response.StatusCode}) after {attempt} attempts at {endpoint}; giving up on this request",
                                Logger.LogLevel.Error);
                            return default;
                        }
                        Logger.Log($"Backend throttling ({(int)response.StatusCode}); waiting {delay.TotalSeconds:0}s before retrying {endpoint}",
                            Logger.LogLevel.Warning);
                        continue;
                    }

                    _backoff.OnSuccess();

                    if (!response.IsSuccessStatusCode)
                    {
                        if (isExpected?.Invoke(content) == true)
                        {
                            Logger.Log($"{endpoint}: {Backoff.Summarize(content)} (expected; ignored)");
                        }
                        else
                        {
                            Logger.Log($"API Error ({response.StatusCode}): {Backoff.Summarize(content)}", Logger.LogLevel.Error);
                        }
                        return default;
                    }

                    return JsonConvert.DeserializeObject<T>(content);
                }
            }
            catch (OperationCanceledException) when (cancellationToken.IsCancellationRequested)
            {
                throw;
            }
            catch (Exception ex)
            {
                Logger.Log($"Failed to send request to {endpoint}: {ex.Message}", Logger.LogLevel.Error);
                return default;
            }
        }

        private async Task WaitOutBackoff(CancellationToken cancellationToken)
        {
            var remaining = _backoff.Remaining(DateTimeOffset.UtcNow);
            if (remaining > TimeSpan.Zero)
            {
                await Task.Delay(remaining, cancellationToken);
            }
        }

        /// <summary>
        /// Stream a video to disk, reporting 0-100 as it goes.
        /// </summary>
        /// <remarks>
        /// The file is written as it arrives rather than buffered in memory --
        /// dashcam clips are large enough that ReadAsByteArrayAsync would be a
        /// problem. No Authorization header: playback URLs point at Supabase
        /// public storage, not at our API.
        ///
        /// Returns the SHA-256 of the bytes written, hashed as they stream past so
        /// the file is never read twice. The backend compares it with the hash it
        /// took at upload: a match proves the analysis ran on the uploaded file.
        /// </remarks>
        public async Task<string> DownloadVideo(
            string videoUrl,
            string destinationPath,
            IProgress<int>? progress = null,
            CancellationToken cancellationToken = default)
        {
            if (string.IsNullOrWhiteSpace(videoUrl))
            {
                throw new InvalidOperationException(
                    "This job has no video_url, so there is nothing to analyze. The upload " +
                    "probably never completed.");
            }

            using var response = await _httpClient.GetAsync(
                videoUrl, HttpCompletionOption.ResponseHeadersRead, cancellationToken);

            if (!response.IsSuccessStatusCode)
            {
                // Never the address: the message is stored with the video, where
                // visitors can read it, and the address opens the original.
                throw new InvalidOperationException(
                    $"Could not download the video ({(int)response.StatusCode} {response.ReasonPhrase})");
            }

            var totalBytes = response.Content.Headers.ContentLength;
            var directory = Path.GetDirectoryName(destinationPath);
            if (!string.IsNullOrWhiteSpace(directory))
            {
                Directory.CreateDirectory(directory);
            }

            using var source = await response.Content.ReadAsStreamAsync(cancellationToken);
            using var destination = new FileStream(
                destinationPath, FileMode.Create, FileAccess.Write, FileShare.None,
                bufferSize: 81920, useAsync: true);

            using var hash = IncrementalHash.CreateHash(HashAlgorithmName.SHA256);
            var buffer = new byte[81920];
            long received = 0;
            var lastReported = -1;
            int read;

            while ((read = await source.ReadAsync(buffer, cancellationToken)) > 0)
            {
                await destination.WriteAsync(buffer.AsMemory(0, read), cancellationToken);
                hash.AppendData(buffer, 0, read);
                received += read;

                // Without Content-Length we cannot compute a percentage, so hold
                // at 0 rather than inventing one.
                if (progress == null || totalBytes is null or <= 0)
                {
                    continue;
                }

                var percent = (int)(received * 100 / totalBytes.Value);
                if (percent != lastReported)
                {
                    lastReported = percent;
                    progress.Report(percent);
                }
            }

            if (received == 0)
            {
                throw new InvalidOperationException("Downloaded an empty file");
            }

            var sha256 = Convert.ToHexString(hash.GetHashAndReset()).ToLowerInvariant();
            Logger.Log($"Downloaded {received:N0} bytes to {destinationPath} (sha256 {sha256})");
            return sha256;
        }

        public async Task<bool> GetWorkerStatus(CancellationToken cancellationToken = default)
        {
            var result = await SendRequest<WorkerStatus>("GET", "/api/videos/worker/status/", cancellationToken: cancellationToken);
            return result != null;
        }

        public async Task<bool> SendHeartbeat(string workerId, string workerName, string status, string? currentJobId = null, string stage = "", int progress = 0, CancellationToken cancellationToken = default)
        {
            var heartbeat = new
            {
                worker_id = workerId,
                worker_name = workerName,
                status = status,
                current_job_id = currentJobId,
                stage = stage,
                progress = progress
            };

            var result = await SendRequest<dynamic>("POST", "/api/videos/worker/heartbeat/", heartbeat, cancellationToken);
            return result != null;
        }

        /// <summary>
        /// Everything the queue window lists, in one request: running, queued,
        /// awaiting review and failed. Null when the request failed.
        /// </summary>
        public Task<QueueBoard?> GetQueueBoard(CancellationToken cancellationToken = default)
            => SendRequest<QueueBoard>("GET", "/api/videos/worker/jobs/board/", cancellationToken: cancellationToken);


        /// <summary>Approve or reject a video for analysis.</summary>
        public async Task<bool> DecideApproval(
            Guid videoId, bool approve, CancellationToken cancellationToken = default)
        {
            var result = await SendRequest<dynamic>(
                "POST",
                $"/api/videos/worker/jobs/{videoId}/approval/",
                new { approve },
                cancellationToken);

            return result != null;
        }

        /// <summary>Set the order the queue will run in.</summary>
        public async Task<bool> ReorderQueue(
            IEnumerable<Guid> videoIds, CancellationToken cancellationToken = default)
        {
            var result = await SendRequest<dynamic>(
                "POST",
                "/api/videos/worker/jobs/reorder/",
                new { video_ids = videoIds.Select(id => id.ToString()).ToList() },
                cancellationToken);

            return result != null;
        }


        public class RequeueResult
        {
            [JsonProperty("requeued")]
            public int Requeued { get; set; }

            [JsonProperty("skipped_current_version")]
            public int SkippedCurrentVersion { get; set; }

            [JsonProperty("target_version")]
            public string TargetVersion { get; set; } = "";
        }

        /// <summary>
        /// Ask the backend to requeue every analyzed video NOT on
        /// <paramref name="analyzerVersion"/>, so an algorithm change can re-run
        /// the whole corpus. Returns null on failure. The version is the
        /// analyzer's own (from analyze.py --version), keeping it the single
        /// source of truth.
        /// </summary>
        public async Task<RequeueResult?> RequeueStaleVersion(
            string workerId, string analyzerVersion, CancellationToken cancellationToken = default)
        {
            return await SendRequest<RequeueResult>(
                "POST",
                "/api/videos/worker/jobs/requeue-stale/",
                new { worker_id = workerId, analyzer_version = analyzerVersion },
                cancellationToken);
        }

        public class ResetStaleResult
        {
            [JsonProperty("reset_count")]
            public int ResetCount { get; set; }
        }

        /// <summary>Free jobs whose worker died mid-analysis.</summary>
        /// <remarks>
        /// A crashed worker leaves its video claimed and "processing" forever:
        /// requeue skips that state so it cannot take a job from a worker that is
        /// genuinely running one, and nothing else clears it.
        /// </remarks>
        public async Task<ResetStaleResult?> ResetStaleJobs(
            int timeoutMinutes, CancellationToken cancellationToken = default)
        {
            return await SendRequest<ResetStaleResult>(
                "POST",
                $"/api/videos/worker/jobs/reset-stale/?timeout_minutes={timeoutMinutes}",
                cancellationToken: cancellationToken);
        }

        public async Task<JobDto?> GetNextPendingJob(CancellationToken cancellationToken = default)
        {
            try
            {
                var result = await SendRequest<dynamic>("GET", "/api/videos/worker/jobs/next/", cancellationToken: cancellationToken);
                if (result == null)
                    return null;

                var jobData = result["job"];
                if (jobData == null)
                    return null;

                var job = JsonConvert.DeserializeObject<JobDto>(jobData.ToString());
                return job;
            }
            catch (Exception ex)
            {
                Logger.Log($"Failed to get next pending job: {ex.Message}", Logger.LogLevel.Error);
                return null;
            }
        }

        public async Task<bool> ClaimJob(Guid jobId, string workerId, string workerName, CancellationToken cancellationToken = default)
        {
            var claimRequest = new
            {
                worker_id = workerId,
                worker_name = workerName
            };

            var result = await SendRequest<dynamic>("POST", $"/api/videos/worker/jobs/{jobId}/claim/", claimRequest, cancellationToken);
            if (result?["success"] == true)
            {
                Logger.Log($"Successfully claimed job {jobId}");
                return true;
            }

            Logger.Log($"Failed to claim job {jobId}: {result?["error"]}", Logger.LogLevel.Error);
            return false;
        }

        public async Task<bool> UpdateJobProgress(Guid jobId, string workerId, string stage, int progress, CancellationToken cancellationToken = default)
        {
            var updateRequest = new
            {
                worker_id = workerId,
                stage = stage,
                progress = progress
            };

            // Progress is sent without waiting for it, so the last update can land
            // just after the job was completed -- which the backend rightly
            // refuses. That is expected, not an error worth a red log line.
            var result = await SendRequest<dynamic>(
                "POST", $"/api/videos/worker/jobs/{jobId}/progress/", updateRequest, cancellationToken,
                isExpected: body => body.Contains("Cannot update job in state"));
            return result?["success"] == true;
        }

        public async Task<bool> CompleteJob(
            Guid jobId, string workerId, AnalysisResult analysisResult, string sourceSha256 = "",
            CancellationToken cancellationToken = default)
        {
            var completeRequest = new
            {
                worker_id = workerId,
                summary = analysisResult.Summary,
                tags = analysisResult.Tags,
                events = analysisResult.Events,
                metadata = analysisResult.Metadata,
                // The chain-of-custody check. Sent beside the metadata, not in
                // it: metadata is public, and this is between worker and backend.
                source_sha256 = sourceSha256,
                // Provenance, for the same reason. Stored in the private
                // evidence record, never with the video.
                @private = analysisResult.PrivateData
            };

            var result = await SendRequest<dynamic>("POST", $"/api/videos/worker/jobs/{jobId}/complete/", completeRequest, cancellationToken);
            if (result?["success"] == true)
            {
                Logger.Log($"Successfully completed job {jobId}");
                return true;
            }

            Logger.Log($"Failed to complete job {jobId}", Logger.LogLevel.Error);
            return false;
        }

        /// <summary>
        /// Send one evidence image to the backend's private store.
        /// </summary>
        /// <remarks>
        /// The worker's SHA-256 travels with the file and the backend recomputes
        /// it, so an image damaged in transit is refused rather than stored as
        /// evidence. A throttled upload waits and is sent again, as SendRequest
        /// does. Returns false on any failure: a missing image is reported, not
        /// fatal to the job.
        /// </remarks>
        public async Task<bool> UploadArtifact(
            Guid jobId, string workerId, AnalysisArtifact artifact, string analyzerVersion,
            CancellationToken cancellationToken = default)
        {
            try
            {
                var bytes = await File.ReadAllBytesAsync(artifact.Path, cancellationToken);
                var sha256 = Convert.ToHexString(SHA256.HashData(bytes)).ToLowerInvariant();

                for (var attempt = 1; ; attempt++)
                {
                    await WaitOutBackoff(cancellationToken);

                    // Built afresh each attempt: disposing a request disposes its body.
                    using var request = new HttpRequestMessage(
                        HttpMethod.Post, $"{_backendUrl}/api/videos/worker/jobs/{jobId}/artifacts/");
                    request.Headers.Add("Authorization", GetAuthorizationHeader());
                    request.Content = ArtifactForm(workerId, artifact, analyzerVersion, bytes, sha256);

                    using var response = await _httpClient.SendAsync(request, cancellationToken);
                    if (Backoff.IsThrottle(response.StatusCode))
                    {
                        var delay = _backoff.OnThrottled(
                            Backoff.ParseRetryAfter(response.Headers.RetryAfter, DateTimeOffset.UtcNow), DateTimeOffset.UtcNow);
                        if (attempt < ThrottledAttempts)
                        {
                            Logger.Log($"Backend throttling ({(int)response.StatusCode}); waiting {delay.TotalSeconds:0}s before sending {artifact.Kind} again",
                                Logger.LogLevel.Warning);
                            continue;
                        }
                    }
                    if (!response.IsSuccessStatusCode)
                    {
                        var error = await response.Content.ReadAsStringAsync(cancellationToken);
                        Logger.Log($"Artifact {artifact.Kind} rejected ({(int)response.StatusCode}): {Backoff.Summarize(error)}", Logger.LogLevel.Warning);
                        return false;
                    }
                    _backoff.OnSuccess();

                    Logger.Log($"Uploaded {artifact.Kind} ({bytes.Length:N0} bytes, sha256 {sha256})");
                    return true;
                }
            }
            catch (OperationCanceledException)
            {
                throw;
            }
            catch (Exception ex)
            {
                Logger.Log($"Failed to upload artifact {artifact.Path}: {ex.Message}", Logger.LogLevel.Warning);
                return false;
            }
        }

        private static MultipartFormDataContent ArtifactForm(
            string workerId, AnalysisArtifact artifact, string analyzerVersion, byte[] bytes, string sha256)
        {
            var form = new MultipartFormDataContent();
            form.Add(new StringContent(workerId), "worker_id");
            form.Add(new StringContent(artifact.Kind), "kind");
            form.Add(new StringContent(artifact.Label ?? ""), "label");
            form.Add(new StringContent(sha256), "sha256");
            form.Add(new StringContent(analyzerVersion ?? ""), "analyzer_version");
            form.Add(new StringContent(artifact.Width.ToString(CultureInfo.InvariantCulture)), "width");
            form.Add(new StringContent(artifact.Height.ToString(CultureInfo.InvariantCulture)), "height");
            if (!string.IsNullOrEmpty(artifact.SourceArtifactId))
            {
                form.Add(new StringContent(artifact.SourceArtifactId), "source_artifact_id");
            }
            if (artifact.Bbox is { Count: 4 } bbox)
            {
                form.Add(new StringContent(JsonConvert.SerializeObject(bbox)), "bbox");
            }
            if (artifact.TSeconds is double seconds)
            {
                form.Add(new StringContent(seconds.ToString(CultureInfo.InvariantCulture)), "t_seconds");
            }

            var file = new ByteArrayContent(bytes);
            file.Headers.ContentType = new MediaTypeHeaderValue(ArtifactUploads.ContentTypeFor(artifact.Path));
            form.Add(file, "file", Path.GetFileName(artifact.Path));
            return form;
        }

        /// <summary>Take the next clip that needs a copy for visitors. Null when there is none.</summary>
        public async Task<CopyJob?> ClaimCopy(string workerId, CancellationToken cancellationToken = default)
        {
            var result = await SendRequest<CopyClaim>(
                "POST", "/api/videos/worker/copies/claim/", new { worker_id = workerId, mutes_voices = true }, cancellationToken);
            return result?.Copy;
        }

        public async Task FailCopy(
            Guid videoId, string workerId, string error, CancellationToken cancellationToken = default)
        {
            await SendRequest<dynamic>(
                "POST", $"/api/videos/worker/copies/{videoId}/fail/", new { worker_id = workerId, error }, cancellationToken);
        }

        /// <summary>
        /// Send a finished copy and its still. Returns null when the backend
        /// accepted them, else the reason.
        /// </summary>
        /// <remarks>
        /// The file is streamed from disk and sent with its SHA-256, like an
        /// evidence image. sourceSha256 is the hash of the download the copy was
        /// made from, so the backend can tell that it is the uploaded file.
        /// muted lists the parts that are silent in the copy, as JSON.
        /// areasVersion is the one the claim named, and foundAreas the list this
        /// worker found and blurred itself; the backend refuses it for a clip
        /// that already has one.
        /// </remarks>
        public async Task<string?> UploadCopy(
            Guid videoId, string workerId, string copyPath, string stillPath, string sourceSha256, string muted,
            long? areasVersion = null, string? foundAreas = null,
            CancellationToken cancellationToken = default)
        {
            string sha256;
            using (var file = File.OpenRead(copyPath))
            {
                sha256 = Convert.ToHexString(await SHA256.HashDataAsync(file, cancellationToken)).ToLowerInvariant();
            }

            for (var attempt = 1; ; attempt++)
            {
                await WaitOutBackoff(cancellationToken);

                // Built afresh each attempt: disposing a request disposes its body.
                using var request = new HttpRequestMessage(
                    HttpMethod.Post, $"{_backendUrl}/api/videos/worker/copies/{videoId}/");
                request.Headers.Add("Authorization", GetAuthorizationHeader());
                var form = new MultipartFormDataContent();
                request.Content = form;
                form.Add(new StringContent(workerId), "worker_id");
                form.Add(new StringContent(sha256), "sha256");
                form.Add(new StringContent(sourceSha256), "source_sha256");
                form.Add(new StringContent(muted), "muted");
                if (areasVersion is long version)
                {
                    form.Add(new StringContent(version.ToString(CultureInfo.InvariantCulture)), "areas_version");
                }
                if (foundAreas != null)
                {
                    form.Add(new StringContent(foundAreas), "areas");
                }
                form.Add(FileContent(copyPath, "video/mp4"), "file", "copy.mp4");
                form.Add(FileContent(stillPath, "image/jpeg"), "poster", "copy.jpg");

                using var response = await _httpClient.SendAsync(request, cancellationToken);
                if (Backoff.IsThrottle(response.StatusCode))
                {
                    _backoff.OnThrottled(
                        Backoff.ParseRetryAfter(response.Headers.RetryAfter, DateTimeOffset.UtcNow), DateTimeOffset.UtcNow);
                    if (attempt < ThrottledAttempts)
                    {
                        continue;
                    }
                }
                if (!response.IsSuccessStatusCode)
                {
                    var error = await response.Content.ReadAsStringAsync(cancellationToken);
                    return $"The backend refused the copy ({(int)response.StatusCode}): {Backoff.Summarize(error)}";
                }
                _backoff.OnSuccess();
                return null;
            }
        }

        /// <summary>Take the next clip whose plates are wanted. Null when the backend gave no answer.</summary>
        public Task<PlateClaim?> ClaimPlates(string workerId, CancellationToken cancellationToken = default) =>
            SendRequest<PlateClaim>(
                "POST", "/api/videos/worker/plates/claim/", new { worker_id = workerId }, cancellationToken);

        /// <summary>`error` is one of the backend's fixed codes, never a message.</summary>
        public async Task FailPlates(PlateJob job, string error, CancellationToken cancellationToken = default)
        {
            await SendRequest<dynamic>(
                "POST", $"/api/videos/worker/plates/{job.VideoId}/fail/", new { claim_id = job.ClaimId, error },
                cancellationToken);
        }

        /// <summary>
        /// Send what plate_reader.py wrote into `folder`. Returns null when the
        /// backend accepted it, else the status code: never what was sent.
        /// </summary>
        public async Task<int?> UploadPlates(
            PlateJob job, string folder, string sourceSha256, CancellationToken cancellationToken = default)
        {
            var result = await File.ReadAllTextAsync(Path.Combine(folder, "result.json"), cancellationToken);
            for (var attempt = 1; ; attempt++)
            {
                await WaitOutBackoff(cancellationToken);

                using var request = new HttpRequestMessage(
                    HttpMethod.Post, $"{_backendUrl}/api/videos/worker/plates/{job.VideoId}/");
                request.Headers.Add("Authorization", GetAuthorizationHeader());
                var form = new MultipartFormDataContent();
                request.Content = form;
                form.Add(new StringContent(job.ClaimId), "claim_id");
                form.Add(new StringContent(sourceSha256), "source_sha256");
                form.Add(new StringContent(result), "result");
                for (var number = 1; File.Exists(Path.Combine(folder, $"plate-{number}.jpg")); number++)
                {
                    form.Add(FileContent(Path.Combine(folder, $"plate-{number}.jpg"), "image/jpeg"),
                        $"picture_{number}", $"plate-{number}.jpg");
                }

                using var response = await _httpClient.SendAsync(request, cancellationToken);
                if (Backoff.IsThrottle(response.StatusCode))
                {
                    _backoff.OnThrottled(
                        Backoff.ParseRetryAfter(response.Headers.RetryAfter, DateTimeOffset.UtcNow), DateTimeOffset.UtcNow);
                    if (attempt < ThrottledAttempts)
                    {
                        continue;
                    }
                }
                if (!response.IsSuccessStatusCode)
                {
                    return (int)response.StatusCode;
                }
                _backoff.OnSuccess();
                return null;
            }
        }

        private static StreamContent FileContent(string path, string contentType)
        {
            var content = new StreamContent(File.OpenRead(path));
            content.Headers.ContentType = new MediaTypeHeaderValue(contentType);
            return content;
        }

        public async Task<bool> FailJob(Guid jobId, string workerId, string error, string stage = "", CancellationToken cancellationToken = default)
        {
            var failRequest = new
            {
                worker_id = workerId,
                error = error,
                stage = stage
            };

            var result = await SendRequest<dynamic>("POST", $"/api/videos/worker/jobs/{jobId}/fail/", failRequest, cancellationToken);
            if (result?["success"] == true)
            {
                Logger.Log($"Marked job {jobId} as failed: {error}");
                return true;
            }

            Logger.Log($"Failed to mark job {jobId} as failed", Logger.LogLevel.Error);
            return false;
        }

        public async Task<bool> CancelJob(Guid jobId, string workerId, string reason = "", CancellationToken cancellationToken = default)
        {
            var cancelRequest = new
            {
                worker_id = workerId,
                reason = reason
            };

            var result = await SendRequest<dynamic>("POST", $"/api/videos/worker/jobs/{jobId}/cancel/", cancelRequest, cancellationToken);
            if (result?["success"] == true)
            {
                Logger.Log($"Successfully cancelled job {jobId}");
                return true;
            }

            Logger.Log($"Failed to cancel job {jobId}", Logger.LogLevel.Error);
            return false;
        }
    }
}
