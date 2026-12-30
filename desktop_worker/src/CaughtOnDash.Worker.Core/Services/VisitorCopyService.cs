using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Net.Http;
using System.Threading;
using System.Threading.Tasks;
using CaughtOnDash.Worker.Models;
using Newtonsoft.Json;

namespace CaughtOnDash.Worker.Services
{
    /// <summary>
    /// Makes the copy of each clip that visitors watch: asks the backend for a
    /// clip, runs visitor_copy.py on it and sends the copy and its still back.
    /// </summary>
    /// <remarks>
    /// A loop of its own beside the job loop. A clip gets its copy whether or
    /// not it is ever approved for analysis, and also on a PC whose job loop
    /// takes no jobs because the risk model cannot run. One clip at a time;
    /// the script runs below normal priority, so an analysis goes first.
    /// </remarks>
    public class VisitorCopyService
    {
        public const string ScriptName = "visitor_copy.py";

        /// <summary>visitor_copy.py's exit code when ffmpeg is not installed.</summary>
        private const int ExitNoFfmpeg = 3;

        /// <summary>Its exit code when the package that finds voices is not installed.</summary>
        private const int ExitNoVoiceFinder = 4;

        /// <summary>visitor_copy.py's exit code when faces and plates cannot be found on this PC.</summary>
        private const int ExitNoBlurTool = 5;

        /// <summary>For one clip. Shorter than the 30 minutes after which the backend gives it out again.</summary>
        private static readonly TimeSpan CopyTimeout = TimeSpan.FromMinutes(25);
        private static readonly TimeSpan CheckTimeout = TimeSpan.FromMinutes(2);

        private readonly WorkerConfig _config;
        private readonly WorkerApiClient _apiClient;
        private readonly LocalVideoStorageService _storageService;
        private readonly TimeSpan _idleDelay;

        /// <summary>Set once the blur tool turned out to be missing: then every clip that needs it would fail.</summary>
        private bool _blurToolMissing;

        public VisitorCopyService(
            WorkerConfig config, WorkerApiClient apiClient, LocalVideoStorageService storageService, TimeSpan? idleDelay = null)
        {
            _config = config;
            _apiClient = apiClient;
            _storageService = storageService;
            _idleDelay = idleDelay ?? TimeSpan.FromSeconds(15);
        }

        /// <summary>
        /// The service for a worker with the Python analyzer, else null: the
        /// placeholder has no Python to run the script with. It has an API
        /// client of its own, because sending a 50 MB copy can take longer than
        /// the shared client waits.
        /// </summary>
        public static VisitorCopyService? Create(WorkerConfig config, LocalVideoStorageService storageService)
        {
            if (!string.Equals((config.Analyzer ?? "").Trim(), "python", StringComparison.OrdinalIgnoreCase))
            {
                return null;
            }
            var client = new WorkerApiClient(new HttpClient { Timeout = TimeSpan.FromMinutes(15) });
            client.Initialize(config.BackendUrl, config.ApiToken);
            return new VisitorCopyService(config, client, storageService);
        }

        /// <summary>
        /// Runs until cancelled and never throws: a failure here must not end
        /// the heartbeats and jobs that run beside it.
        /// </summary>
        public async Task RunAsync(CancellationToken cancellationToken)
        {
            try
            {
                // Before the first claim, so a PC without the tool uses up no attempts.
                var problem = await CheckToolAsync(cancellationToken);
                if (problem != null)
                {
                    Logger.Log($"Not making copies for visitors: {problem}. New public clips stay \"being prepared\".",
                        Logger.LogLevel.Warning);
                    return;
                }

                while (!cancellationToken.IsCancellationRequested && !_blurToolMissing)
                {
                    var worked = false;
                    try
                    {
                        worked = await MakeNextCopyAsync(cancellationToken);
                    }
                    catch (Exception ex) when (!cancellationToken.IsCancellationRequested)
                    {
                        Logger.Log($"Visitor copy loop error: {ex.Message}", Logger.LogLevel.Error);
                    }
                    if (!worked && !_blurToolMissing)
                    {
                        await Task.Delay(_idleDelay, cancellationToken);
                    }
                }
                if (_blurToolMissing)
                {
                    // Going on would use up the attempts of every waiting clip.
                    Logger.Log("No more copies for visitors until the blur tool is set up (see analyzer/README.md) " +
                        "and the worker is restarted and connected again. Analysis goes on.", Logger.LogLevel.Warning);
                }
            }
            catch (OperationCanceledException)
            {
            }
            catch (Exception ex)
            {
                Logger.Log($"Making copies for visitors stopped: {ex.Message}", Logger.LogLevel.Error);
            }
        }

        /// <summary>Make one copy. False when there was none to make or it failed.</summary>
        public async Task<bool> MakeNextCopyAsync(CancellationToken cancellationToken)
        {
            var job = await _apiClient.ClaimCopy(_config.WorkerId, cancellationToken);
            if (job == null)
            {
                return false;
            }

            var directory = _storageService.GetCopyDirectory(job.VideoId);
            try
            {
                Logger.Log($"Making the visitors' copy of {job.VideoId}");
                _storageService.CleanupDirectory(directory);
                var source = Path.Combine(directory, "original");
                var copy = Path.Combine(directory, "copy.mp4");
                var still = Path.Combine(directory, "copy.jpg");
                var areas = Path.Combine(directory, "areas.json");
                var findAreas = job.AreasVersion != null && job.Areas == null;
                if (findAreas && (string.IsNullOrWhiteSpace(_config.BlurPython) || string.IsNullOrWhiteSpace(_config.BlurModels)))
                {
                    throw new BlurToolMissingException("BlurPython and BlurModels are not set in appsettings.json");
                }

                var sourceSha256 = await _apiClient.DownloadVideo(job.VideoUrl, source, null, cancellationToken);
                if (job.Areas != null)
                {
                    await File.WriteAllTextAsync(areas, job.Areas.ToString(Formatting.None), cancellationToken);
                }
                var muted = await RunScriptAsync(source, copy, still, job, areas, cancellationToken);
                var foundAreas = findAreas ? await File.ReadAllTextAsync(areas, cancellationToken) : null;
                var error = await _apiClient.UploadCopy(
                    job.VideoId, _config.WorkerId, copy, still, sourceSha256, muted,
                    job.AreasVersion, foundAreas, cancellationToken);
                if (error != null)
                {
                    throw new InvalidOperationException(error);
                }
                Logger.Log(job.AreasVersion == null
                    ? $"The visitors' copy of {job.VideoId} is stored"
                    : $"The visitors' copy of {job.VideoId} is stored; its owner may have to approve it first");
                return true;
            }
            catch (Exception ex)
            {
                // Before the report, so that the loop also ends when that fails.
                _blurToolMissing |= ex is BlurToolMissingException;
                var cancelled = cancellationToken.IsCancellationRequested;
                var reason = cancelled ? "The worker was stopped." : ex.Message;
                Logger.Log($"No visitors' copy of {job.VideoId}: {reason}", Logger.LogLevel.Warning);
                // On a fresh token: this one may already be cancelled.
                await _apiClient.FailCopy(job.VideoId, _config.WorkerId, reason, CancellationToken.None);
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

        /// <summary>Why copies cannot be made here, or null when they can.</summary>
        private async Task<string?> CheckToolAsync(CancellationToken cancellationToken)
        {
            try
            {
                var (exitCode, _, stderr) = await RunPythonAsync(new[] { "--check" }, CheckTimeout, cancellationToken);
                return exitCode == 0 ? null : DescribeFailure(exitCode, stderr);
            }
            catch (Exception ex) when (!cancellationToken.IsCancellationRequested)
            {
                return ex.Message;
            }
        }

        /// <summary>Make the copy and return the parts that are silent in it, as JSON.</summary>
        private async Task<string> RunScriptAsync(
            string source, string copy, string still, CopyJob job, string areas, CancellationToken cancellationToken)
        {
            var arguments = new List<string>
            {
                source, "--output", copy, "--poster", still,
                "--max-bytes", job.MaxBytes.ToString(System.Globalization.CultureInfo.InvariantCulture),
            };
            if (job.Areas != null)
            {
                arguments.AddRange(new[] { "--areas", areas });
            }
            else if (job.AreasVersion != null)
            {
                arguments.AddRange(new[]
                {
                    "--find-areas", areas, "--blur-python", _config.BlurPython, "--blur-models", _config.BlurModels,
                });
                if (!string.IsNullOrWhiteSpace(_config.BlurCudaLibraries))
                {
                    arguments.AddRange(new[] { "--cuda-libraries", _config.BlurCudaLibraries });
                }
            }
            if (job.Voices?.Mute == null)
            {
                arguments.Add("--mute-voices");
            }
            else
            {
                arguments.Add("--mute");
                arguments.Add(JsonConvert.SerializeObject(job.Voices.Mute));
            }
            var (exitCode, stdout, stderr) = await RunPythonAsync(arguments.ToArray(), CopyTimeout, cancellationToken);
            if (exitCode == ExitNoBlurTool)
            {
                throw new BlurToolMissingException(DescribeFailure(exitCode, stderr));
            }
            if (exitCode != 0 || !File.Exists(copy) || !File.Exists(still))
            {
                throw new InvalidOperationException(DescribeFailure(exitCode, stderr));
            }
            return JsonConvert.SerializeObject(ReadMuted(stdout));
        }

        private static List<double[]> ReadMuted(string stdout)
        {
            // The last line: a package may print something of its own before it.
            var lines = stdout.Split('\n', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries);
            CopyResult? result = null;
            try
            {
                result = lines.Length > 0 ? JsonConvert.DeserializeObject<CopyResult>(lines[^1]) : null;
            }
            catch (JsonException)
            {
            }
            return result?.Muted
                ?? throw new InvalidOperationException($"{ScriptName} did not say what is silent in the copy");
        }

        /// <summary>Faces and plates cannot be found on this PC, whatever the clip.</summary>
        private sealed class BlurToolMissingException : InvalidOperationException
        {
            public BlurToolMissingException(string reason) : base($"The blur tool is missing: {reason}")
            {
            }
        }

        public static string DescribeFailure(int exitCode, string stderr)
        {
            if (exitCode == ExitNoFfmpeg)
            {
                return "ffmpeg is not installed (pip install -r requirements.txt in the analyzer's environment)";
            }
            if (exitCode == ExitNoVoiceFinder)
            {
                return "the voice finder is not installed (pip install -r requirements.txt in the analyzer's environment)";
            }
            // The last line only: the rest of a traceback says nothing to a reader.
            var lines = stderr.Split('\n', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries);
            return lines.Length > 0 ? lines[^1] : $"{ScriptName} ended with code {exitCode}";
        }

        /// <summary>Runs the script. Virtual so tests need no Python.</summary>
        protected virtual async Task<(int ExitCode, string Stdout, string Stderr)> RunPythonAsync(
            string[] arguments, TimeSpan timeout, CancellationToken cancellationToken)
        {
            var script = Path.Combine(
                Path.GetDirectoryName(PythonAnalyzer.ResolveScriptPath(_config)) ?? "", ScriptName);
            if (!File.Exists(script))
            {
                throw new InvalidOperationException($"{ScriptName} not found at '{script}'");
            }

            var startInfo = new ProcessStartInfo
            {
                FileName = _config.PythonExecutable,
                RedirectStandardOutput = true,
                RedirectStandardError = true,
                UseShellExecute = false,
                CreateNoWindow = true,
                WorkingDirectory = Path.GetDirectoryName(script) ?? Environment.CurrentDirectory,
            };
            startInfo.ArgumentList.Add(script);
            foreach (var argument in arguments)
            {
                startInfo.ArgumentList.Add(argument);
            }

            using var process = new Process { StartInfo = startInfo };
            process.Start();
            using var timeoutSource = new CancellationTokenSource(timeout);
            using var linked = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken, timeoutSource.Token);
            try
            {
                // Both pipes at once, so neither can fill up and block the script.
                var stdout = process.StandardOutput.ReadToEndAsync(linked.Token);
                var stderr = process.StandardError.ReadToEndAsync(linked.Token);
                await process.WaitForExitAsync(linked.Token);
                return (process.ExitCode, await stdout, await stderr);
            }
            catch (OperationCanceledException)
            {
                PythonAnalyzer.KillProcessTree(process);
                if (!cancellationToken.IsCancellationRequested)
                {
                    throw new TimeoutException($"{ScriptName} did not finish within {timeout.TotalMinutes:0} minutes");
                }
                throw;
            }
        }
    }
}
