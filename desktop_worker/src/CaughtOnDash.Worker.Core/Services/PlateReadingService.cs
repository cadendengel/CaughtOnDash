using System;
using System.Collections.Generic;
using System.IO;
using System.Threading;
using System.Threading.Tasks;
using CaughtOnDash.Worker.Models;

namespace CaughtOnDash.Worker.Services
{
    /// <summary>
    /// Reads the plates of a clip whose owner asked for it: runs
    /// plate_reader.py and sends the result back.
    /// </summary>
    /// <remarks>
    /// VisitorCopyService calls this when it has no copy to make, so that the
    /// two never share the graphics card. What was read is in no log line and
    /// in no failure report: those hold fixed codes, an exit code or a type.
    /// </remarks>
    public class PlateReadingService
    {
        public const string ScriptName = "plate_reader.py";

        /// <summary>plate_reader.py's exit codes for a clip that cannot be read and for a missing tool.</summary>
        private const int ExitUnreadable = 1;
        private const int ExitNotInstalled = 3;

        /// <summary>For one clip. Shorter than the 30 minutes after which the backend gives it out again.</summary>
        private static readonly TimeSpan ReadTimeout = TimeSpan.FromMinutes(25);
        private static readonly TimeSpan CheckTimeout = TimeSpan.FromMinutes(2);

        /// <summary>After a claim the backend did not answer; one from before this feature never will.</summary>
        private static readonly TimeSpan NoAnswerDelay = TimeSpan.FromMinutes(10);

        private readonly WorkerConfig _config;
        private readonly WorkerApiClient _apiClient;
        private readonly LocalVideoStorageService _storageService;

        /// <summary>Whether plates can be read on this PC; null until it was checked.</summary>
        private bool? _available;
        private DateTimeOffset _notBefore = DateTimeOffset.MinValue;

        public PlateReadingService(WorkerConfig config, WorkerApiClient apiClient, LocalVideoStorageService storageService)
        {
            _config = config;
            _apiClient = apiClient;
            _storageService = storageService;
        }

        /// <summary>Read the plates of one clip. False when no clip waited or it failed.</summary>
        public async Task<bool> ReadNextAsync(CancellationToken cancellationToken)
        {
            // Before the first claim, so a PC without the tool uses up no attempts.
            _available ??= await CheckToolAsync(cancellationToken);
            if (_available == false || DateTimeOffset.UtcNow < _notBefore)
            {
                return false;
            }
            var claim = await _apiClient.ClaimPlates(_config.WorkerId, cancellationToken);
            if (claim == null)
            {
                _notBefore = DateTimeOffset.UtcNow + NoAnswerDelay;
                return false;
            }
            return claim.Reading != null && await ReadAsync(claim.Reading, cancellationToken);
        }

        private async Task<bool> ReadAsync(PlateJob job, CancellationToken cancellationToken)
        {
            var directory = _storageService.GetPlateDirectory(job.VideoId);
            var failure = "download";
            try
            {
                Logger.Log($"Reading the plates of {job.VideoId}, as its owner asked");
                _storageService.CleanupDirectory(directory);
                var source = Path.Combine(directory, "original");
                var output = Path.Combine(directory, "result");
                var sourceSha256 = await _apiClient.DownloadVideo(job.VideoUrl, source, null, cancellationToken);

                failure = "failed";
                var arguments = new List<string> { source, "--output", output };
                arguments.AddRange(ToolArguments());
                var (exitCode, _) = await RunPythonAsync(arguments.ToArray(), ReadTimeout, cancellationToken);
                if (exitCode != 0)
                {
                    failure = exitCode == ExitUnreadable ? "unreadable" : "failed";
                    if (exitCode == ExitNotInstalled)
                    {
                        SetUnavailable($"{ScriptName} ended with code {exitCode}");
                    }
                    throw new InvalidOperationException($"{ScriptName} ended with code {exitCode}");
                }

                var status = await _apiClient.UploadPlates(job, output, sourceSha256, cancellationToken);
                if (status != null)
                {
                    throw new InvalidOperationException($"the backend refused the result ({status})");
                }
                Logger.Log($"The plates of {job.VideoId} are stored for its owner");
                return true;
            }
            catch (Exception ex)
            {
                if (ex is TimeoutException)
                {
                    failure = "too_long";
                }
                var cancelled = cancellationToken.IsCancellationRequested;
                // Only messages written here; any other could quote a file's content.
                var reason = cancelled ? "the worker was stopped"
                    : ex is InvalidOperationException or TimeoutException ? ex.Message : ex.GetType().Name;
                Logger.Log($"The plates of {job.VideoId} were not read: {reason}", Logger.LogLevel.Warning);
                // On a fresh token: this one may already be cancelled.
                await _apiClient.FailPlates(job, failure, CancellationToken.None);
                if (cancelled)
                {
                    throw;
                }
                return false;
            }
            finally
            {
                _storageService.CleanupDirectory(directory);
            }
        }

        private async Task<bool> CheckToolAsync(CancellationToken cancellationToken)
        {
            if (string.IsNullOrWhiteSpace(_config.BlurPython) || string.IsNullOrWhiteSpace(_config.BlurModels))
            {
                return SetUnavailable("BlurPython and BlurModels are not set in appsettings.json");
            }
            try
            {
                var arguments = new List<string> { "--check" };
                arguments.AddRange(ToolArguments());
                var (exitCode, stderr) = await RunPythonAsync(arguments.ToArray(), CheckTimeout, cancellationToken);
                // No clip was read, so this line can only name what is missing.
                return exitCode == 0 || SetUnavailable($"code {exitCode}: {stderr.Trim()}");
            }
            catch (Exception ex) when (!cancellationToken.IsCancellationRequested)
            {
                return SetUnavailable(ex.Message);
            }
        }

        private bool SetUnavailable(string reason)
        {
            _available = false;
            Logger.Log($"Not reading plates on this PC until it is set up (see analyzer/README.md) and the worker is " +
                $"connected again: {reason}", Logger.LogLevel.Warning);
            return false;
        }

        private IEnumerable<string> ToolArguments()
        {
            yield return "--models";
            yield return _config.BlurModels;
            if (!string.IsNullOrWhiteSpace(_config.BlurCudaLibraries))
            {
                yield return "--cuda-libraries";
                yield return _config.BlurCudaLibraries;
            }
        }

        /// <summary>Runs the script. Virtual so tests need no Python.</summary>
        protected virtual async Task<(int ExitCode, string Stderr)> RunPythonAsync(
            string[] arguments, TimeSpan timeout, CancellationToken cancellationToken)
        {
            var (exitCode, _, stderr) = await PythonScript.RunAsync(
                _config.BlurPython, PythonScript.Find(_config, ScriptName), arguments, timeout, cancellationToken,
                belowNormalPriority: true);
            return (exitCode, stderr);
        }
    }
}
