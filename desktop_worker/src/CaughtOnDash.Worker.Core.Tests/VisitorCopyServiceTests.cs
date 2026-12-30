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
                        ? $"{{\"video_id\":\"{_videoId}\",\"video_url\":\"http://localhost/original?token=secret\",\"max_bytes\":1234{Voices}}}"
                        : "null";
                    return Json(HttpStatusCode.OK, $"{{\"copy\":{copy}}}");
                }
                if (path.EndsWith("/fail/"))
                {
                    FailBody = await request.Content!.ReadAsStringAsync(cancellationToken);
                    return Json(HttpStatusCode.OK, "{\"success\":true}");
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

            public Service(WorkerApiClient client, LocalVideoStorageService storage)
                : base(new WorkerConfig { WorkerId = "pc-1" }, client, storage, TimeSpan.FromMilliseconds(5))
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
                if (CopyAnswer.Item1 == 0)
                {
                    await File.WriteAllBytesAsync(arguments[2], Copy, cancellationToken);
                    await File.WriteAllTextAsync(arguments[4], "still", cancellationToken);
                }
                return (CopyAnswer.Item1, Printed, CopyAnswer.Item2);
            }
        }

        private Service Make(Backend backend)
        {
            var client = new WorkerApiClient(new HttpClient(backend));
            client.Initialize("http://localhost", "token");
            return new Service(client, _storage);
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
