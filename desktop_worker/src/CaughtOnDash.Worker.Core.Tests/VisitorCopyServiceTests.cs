using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Net;
using System.Net.Http;
using System.Net.Http.Headers;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using CaughtOnDash.Worker.Models;
using CaughtOnDash.Worker.Services;
using Newtonsoft.Json;
using Xunit;

namespace CaughtOnDash.Worker.Core.Tests
{
    /// <summary>A clip visitors wait for gets its copy, and a failure is reported and never spreads.</summary>
    public sealed class VisitorCopyServiceTests
    {
        private static readonly byte[] Original = Encoding.UTF8.GetBytes("the uploaded file");
        private static readonly byte[] Copy = Encoding.UTF8.GetBytes("the copy");

        private readonly Guid _videoId = Guid.NewGuid();
        private readonly LocalVideoStorageService _storage = new();

        /// <summary>Plays the backend and the storage; keeps what was sent.</summary>
        private sealed class Backend : HttpMessageHandler
        {
            private readonly Guid _videoId;
            public int ClaimsLeft = 1;
            /// <summary>More fields of the claim, such as the areas to blur.</summary>
            public string ClaimExtra = "";
            public HttpStatusCode FailStatus = HttpStatusCode.OK;
            public HttpStatusCode DownloadStatus = HttpStatusCode.OK;
            public readonly Queue<HttpStatusCode> UploadAnswers = new();
            public readonly List<string> Requests = new();
            public readonly List<Dictionary<string, string>> Uploads = new();
            public string FailBody = "";
            public string ClaimBody = "";
            public string Voices = "";

            public Backend(Guid videoId) => _videoId = videoId;

            protected override async Task<HttpResponseMessage> SendAsync(
                HttpRequestMessage request, CancellationToken cancellationToken)
            {
                cancellationToken.ThrowIfCancellationRequested();
                var path = request.RequestUri!.AbsolutePath;
                lock (Requests)
                {
                    Requests.Add(path);
                }
                if (path == "/original")
                {
                    return new HttpResponseMessage(DownloadStatus) { Content = new ByteArrayContent(Original) };
                }
                if (path.EndsWith("/claim/"))
                {
                    ClaimBody = await request.Content!.ReadAsStringAsync(cancellationToken);
                    var copy = ClaimsLeft-- > 0
                        ? $"{{\"video_id\":\"{_videoId}\",\"video_url\":\"http://localhost/original?token=secret\",\"max_bytes\":1234{Voices}{ClaimExtra}}}"
                        : "null";
                    return Json(HttpStatusCode.OK, $"{{\"copy\":{copy}}}");
                }
                if (path.EndsWith("/fail/"))
                {
                    FailBody = await request.Content!.ReadAsStringAsync(cancellationToken);
                    return Json(FailStatus, "{\"success\":true}");
                }
                var parts = new Dictionary<string, string>();
                foreach (var part in (MultipartFormDataContent)request.Content!)
                {
                    parts[part.Headers.ContentDisposition!.Name!.Trim('"')] =
                        await part.ReadAsStringAsync(cancellationToken);
                }
                Uploads.Add(parts);
                var answer = Json(UploadAnswers.Count > 0 ? UploadAnswers.Dequeue() : HttpStatusCode.OK, "{\"success\":true}");
                // Short enough that a test waiting it out costs nothing.
                answer.Headers.RetryAfter = new RetryConditionHeaderValue(TimeSpan.FromMilliseconds(10));
                return answer;
            }

            private static HttpResponseMessage Json(HttpStatusCode status, string body) =>
                new(status) { Content = new StringContent(body, Encoding.UTF8, "application/json") };
        }

        /// <summary>The service with a stand-in for visitor_copy.py.</summary>
        private sealed class Service : VisitorCopyService
        {
            public readonly List<string[]> Runs = new();
            public (int, string) CheckAnswer = (0, "");
            public (int, string) CopyAnswer = (0, "");
            public string Printed = "a warning\n{\"size_bytes\": 8, \"muted\": [[1.5, 3.07]]}\n";
            public Func<CancellationToken, Task>? During;
            /// <summary>What the script was given with --areas.</summary>
            public string GivenAreas = "";

            public Service(WorkerApiClient client, LocalVideoStorageService storage, WorkerConfig config)
                : base(config, client, storage, TimeSpan.FromMilliseconds(5))
            {
            }

            protected override async Task<(int ExitCode, string Stdout, string Stderr)> RunPythonAsync(
                string[] arguments, TimeSpan timeout, CancellationToken cancellationToken)
            {
                Runs.Add(arguments);
                if (arguments[0] == "--check")
                {
                    return (CheckAnswer.Item1, "", CheckAnswer.Item2);
                }
                Assert.Equal(Original, await File.ReadAllBytesAsync(arguments[0], cancellationToken));
                if (During != null)
                {
                    await During(cancellationToken);
                }
                if (Array.IndexOf(arguments, "--areas") is var given and > 0)
                {
                    GivenAreas = await File.ReadAllTextAsync(arguments[given + 1], cancellationToken);
                }
                if (CopyAnswer.Item1 == 0)
                {
                    if (Array.IndexOf(arguments, "--find-areas") is var found and > 0)
                    {
                        await File.WriteAllTextAsync(arguments[found + 1], FoundAreas, cancellationToken);
                    }
                    await File.WriteAllBytesAsync(arguments[2], Copy, cancellationToken);
                    await File.WriteAllTextAsync(arguments[4], "still", cancellationToken);
                }
                return (CopyAnswer.Item1, Printed, CopyAnswer.Item2);
            }
        }

        private const string FoundAreas = "{\"width\": 64, \"height\": 48, \"fps\": 5.0, \"areas\": []}";

        private static WorkerConfig WithBlurTool() => new()
        {
            WorkerId = "pc-1", BlurPython = "blur-python", BlurModels = "models", BlurCudaLibraries = "cuda",
        };

        private Service Make(Backend backend, WorkerConfig? config = null)
        {
            var client = new WorkerApiClient(new HttpClient(backend));
            client.Initialize("http://localhost", "token");
            return new Service(client, _storage, config ?? new WorkerConfig { WorkerId = "pc-1" });
        }

        private static string Sha256(byte[] bytes) => Convert.ToHexString(SHA256.HashData(bytes)).ToLowerInvariant();

        [Fact]
        public async Task ItSendsTheCopyWithBothHashesAndCleansUp()
        {
            var backend = new Backend(_videoId);
            var service = Make(backend);

            Assert.True(await service.MakeNextCopyAsync(CancellationToken.None));

            var sent = Assert.Single(backend.Uploads);
            Assert.Equal("pc-1", sent["worker_id"]);
            Assert.Equal(Sha256(Copy), sent["sha256"]);
            Assert.Equal(Sha256(Original), sent["source_sha256"]);
            Assert.Equal("the copy", sent["file"]);
            Assert.Equal("still", sent["poster"]);
            Assert.Equal("[[1.5,3.07]]", sent["muted"]);
            Assert.Equal(new[] { "--max-bytes", "1234", "--mute-voices" }, service.Runs.Single().TakeLast(3));
            Assert.Contains("\"mutes_voices\":true", backend.ClaimBody);
            Assert.False(sent.ContainsKey("areas_version") || sent.ContainsKey("areas"));
            Assert.Contains($"/api/videos/worker/copies/{_videoId}/", backend.Requests);
            Assert.False(Directory.Exists(_storage.GetCopyDirectory(_videoId)));
            Assert.False(await service.MakeNextCopyAsync(CancellationToken.None));
        }

        [Theory]
        [InlineData(",\"voices\":{\"mute\":[[0.5,2.0],[10,12.25]]}", "--mute", "[[0.5,2.0],[10.0,12.25]]")]
        [InlineData(",\"voices\":{\"mute\":[]}", "--mute", "[]")]
        [InlineData(",\"voices\":{\"find\":true}", "1234", "--mute-voices")]
        public async Task ItMutesWhatTheBackendAsksFor(string voices, string beforeLast, string last)
        {
            var service = Make(new Backend(_videoId) { Voices = voices });

            Assert.True(await service.MakeNextCopyAsync(CancellationToken.None));

            Assert.Equal(new[] { beforeLast, last }, service.Runs.Single().TakeLast(2));
        }

        [Theory]
        [InlineData("")]
        [InlineData("not json")]
        [InlineData("{\"size_bytes\": 8}")]
        public async Task ACopyThatDoesNotSayWhatIsSilentIsNotSent(string printed)
        {
            var backend = new Backend(_videoId);
            var service = Make(backend);
            service.Printed = printed;

            Assert.False(await service.MakeNextCopyAsync(CancellationToken.None));

            Assert.Empty(backend.Uploads);
            Assert.Contains("did not say what is silent", backend.FailBody);
        }

        [Fact]
        public async Task WithoutAListItFindsTheAreasAndSendsThem()
        {
            var backend = new Backend(_videoId) { ClaimExtra = ",\"areas\":null,\"areas_version\":0" };
            var service = Make(backend, WithBlurTool());

            Assert.True(await service.MakeNextCopyAsync(CancellationToken.None));

            var run = service.Runs.Single();
            Assert.Equal("--find-areas", run[7]);
            Assert.Equal(
                new[] { "--blur-python", "blur-python", "--blur-models", "models", "--cuda-libraries", "cuda" }, run[9..^1]);
            Assert.Equal("--mute-voices", run[^1]);
            var sent = Assert.Single(backend.Uploads);
            Assert.Equal("0", sent["areas_version"]);
            Assert.Equal(FoundAreas, sent["areas"]);
            Assert.False(Directory.Exists(_storage.GetCopyDirectory(_videoId)));
        }

        [Theory]
        [InlineData("{\"width\":64,\"height\":48,\"areas\":[{\"start\":0.0,\"end\":1.234,\"box\":[1.5,2.0,3.0,4.0],\"kind\":\"other\"}]}")]
        [InlineData("{\"width\":64,\"height\":48,\"areas\":[]}")]
        public async Task TheOwnersListIsBlurredAndNothingIsLookedFor(string areas)
        {
            var backend = new Backend(_videoId) { ClaimExtra = $",\"areas\":{areas},\"areas_version\":7" };
            var service = Make(backend);  // needs no blur tool

            Assert.True(await service.MakeNextCopyAsync(CancellationToken.None));

            Assert.Equal(areas, service.GivenAreas);
            Assert.DoesNotContain("--find-areas", service.Runs.Single());
            var sent = Assert.Single(backend.Uploads);
            Assert.Equal("7", sent["areas_version"]);
            Assert.False(sent.ContainsKey("areas"));
        }

        [Theory]
        [InlineData(false, HttpStatusCode.OK)]
        [InlineData(true, HttpStatusCode.OK)]
        [InlineData(true, HttpStatusCode.InternalServerError)]
        public async Task WithoutTheBlurToolOneClipFailsAndTheLoopEnds(bool configured, HttpStatusCode failAnswer)
        {
            var backend = new Backend(_videoId)
            {
                ClaimsLeft = 5, ClaimExtra = ",\"areas\":null,\"areas_version\":0", FailStatus = failAnswer,
            };
            var service = Make(backend, configured ? WithBlurTool() : null);
            service.CopyAnswer = (5, "Error: no model\n");
            using var stop = new CancellationTokenSource(TimeSpan.FromSeconds(30));

            await service.RunAsync(stop.Token);

            Assert.False(stop.IsCancellationRequested);
            Assert.Equal(4, backend.ClaimsLeft);
            Assert.Empty(backend.Uploads);
            Assert.Contains("The blur tool is missing", backend.FailBody);
            Assert.Contains(configured ? "no model" : "BlurPython", backend.FailBody);
            // Without the settings the clip is not even downloaded.
            Assert.Equal(configured, backend.Requests.Contains("/original"));
        }

        [Fact]
        public void SettingsFromBeforeTheBlurToolStillLoad()
        {
            var config = JsonConvert.DeserializeObject<WorkerConfig>("{\"Analyzer\":\"python\"}")!;
            Assert.Equal("", config.BlurPython + config.BlurModels + config.BlurCudaLibraries);
        }

        [Fact]
        public async Task AFailingScriptIsReportedWithItsLastLine()
        {
            var backend = new Backend(_videoId);
            var service = Make(backend);
            service.CopyAnswer = (1, "Traceback\nthe still is damaged\n");

            Assert.False(await service.MakeNextCopyAsync(CancellationToken.None));

            Assert.Contains("the still is damaged", backend.FailBody);
            Assert.DoesNotContain("Traceback", backend.FailBody);
            Assert.Empty(backend.Uploads);
            Assert.False(Directory.Exists(_storage.GetCopyDirectory(_videoId)));
        }

        [Fact]
        public async Task AFailedDownloadDoesNotNameTheAddress()
        {
            var backend = new Backend(_videoId) { DownloadStatus = HttpStatusCode.InternalServerError };

            Assert.False(await Make(backend).MakeNextCopyAsync(CancellationToken.None));

            Assert.Contains("500", backend.FailBody);
            Assert.DoesNotContain("token=secret", backend.FailBody);
        }

        [Fact]
        public async Task ARefusedCopyIsReportedAndAThrottledOneIsSentAgain()
        {
            var refused = new Backend(_videoId);
            refused.UploadAnswers.Enqueue(HttpStatusCode.Conflict);
            Assert.False(await Make(refused).MakeNextCopyAsync(CancellationToken.None));
            Assert.Contains("409", refused.FailBody);
            Assert.Single(refused.Uploads);

            var throttled = new Backend(_videoId);
            throttled.UploadAnswers.Enqueue(HttpStatusCode.TooManyRequests);
            Assert.True(await Make(throttled).MakeNextCopyAsync(CancellationToken.None));
            Assert.Equal(2, throttled.Uploads.Count);
        }

        [Fact]
        public async Task WithoutTheToolItClaimsNothing()
        {
            var backend = new Backend(_videoId);
            var service = Make(backend);
            service.CheckAnswer = (3, "");

            await service.RunAsync(CancellationToken.None);

            Assert.Empty(backend.Requests);
        }

        [Fact]
        public async Task TheLoopGoesOnAfterAFailureAndEndsWhenStopped()
        {
            var backend = new Backend(_videoId) { ClaimsLeft = 2 };
            var service = Make(backend);
            service.CopyAnswer = (1, "broken clip");
            using var stop = new CancellationTokenSource(TimeSpan.FromSeconds(30));
            var loop = service.RunAsync(stop.Token);

            while (service.Runs.Count < 3 && !stop.IsCancellationRequested)
            {
                await Task.Delay(5);
            }
            stop.Cancel();
            await loop;

            Assert.Equal(3, service.Runs.Count);  // the check and both clips
        }

        [Fact]
        public async Task StoppingWhileACopyIsMadeGivesTheClipBack()
        {
            var backend = new Backend(_videoId);
            var service = Make(backend);
            using var stop = new CancellationTokenSource();
            service.During = token =>
            {
                stop.Cancel();
                return Task.Delay(Timeout.Infinite, token);
            };

            await service.RunAsync(stop.Token);

            Assert.Contains("stopped", backend.FailBody);
            Assert.False(Directory.Exists(_storage.GetCopyDirectory(_videoId)));
        }

        [Fact]
        public void OnlyTheExitCodeForAMissingToolNamesIt()
        {
            Assert.Contains("voice finder is not installed", VisitorCopyService.DescribeFailure(4, "x"));
            Assert.Contains("ffmpeg is not installed", VisitorCopyService.DescribeFailure(3, "x"));
            Assert.Equal("visitor_copy.py ended with code 1", VisitorCopyService.DescribeFailure(1, " \n"));
        }

        [Fact]
        public void ThePlaceholderAnalyzerMakesNoCopies()
        {
            Assert.Null(VisitorCopyService.Create(new WorkerConfig(), _storage));
            Assert.NotNull(VisitorCopyService.Create(
                new WorkerConfig { Analyzer = " Python ", BackendUrl = "http://localhost" }, _storage));
        }
    }
}
