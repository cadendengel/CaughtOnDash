using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Net;
using System.Net.Http;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using CaughtOnDash.Worker.Models;
using CaughtOnDash.Worker.Services;
using Xunit;

namespace CaughtOnDash.Worker.Core.Tests
{
    /// <summary>Plates are read only when asked for, after the copies, and never named in a failure.</summary>
    public sealed class PlateReadingServiceTests
    {
        private static readonly byte[] Original = Encoding.UTF8.GetBytes("the uploaded file");
        private const string Result = "{\"checked_seconds\": 3.0, \"plates\": [{\"text\": \"AB12CD\"}]}";

        private readonly Guid _videoId = Guid.NewGuid();
        private readonly LocalVideoStorageService _storage = new();

        private sealed class Backend : HttpMessageHandler
        {
            private readonly Guid _videoId;
            public int CopiesLeft;
            public int ClaimsLeft = 1;
            public HttpStatusCode ClaimStatus = HttpStatusCode.OK;
            public HttpStatusCode DownloadStatus = HttpStatusCode.OK;
            public HttpStatusCode UploadStatus = HttpStatusCode.OK;
            public readonly List<string> Requests = new();
            public Dictionary<string, string>? Upload;
            public string FailBody = "";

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
                switch (path)
                {
                    case "/original":
                        return new HttpResponseMessage(DownloadStatus) { Content = new ByteArrayContent(Original) };
                    case "/api/videos/worker/copies/claim/":
                        return Json(HttpStatusCode.OK, CopiesLeft-- > 0
                            ? $"{{\"copy\":{{\"video_id\":\"{_videoId}\",\"video_url\":\"http://localhost/original\"}}}}"
                            : "{\"copy\":null}");
                    case "/api/videos/worker/plates/claim/":
                        return Json(ClaimStatus, ClaimsLeft-- > 0
                            ? $"{{\"reading\":{{\"video_id\":\"{_videoId}\",\"claim_id\":\"claim-1\",\"video_url\":\"http://localhost/original\"}}}}"
                            : "{\"reading\":null}");
                }
                if (path.EndsWith("/fail/"))
                {
                    FailBody = await request.Content!.ReadAsStringAsync(cancellationToken);
                    return Json(HttpStatusCode.OK, "{}");
                }
                if (path.Contains("/plates/"))
                {
                    Upload = new Dictionary<string, string>();
                    foreach (var part in (MultipartFormDataContent)request.Content!)
                    {
                        Upload[part.Headers.ContentDisposition!.Name!.Trim('"')] =
                            await part.ReadAsStringAsync(cancellationToken);
                    }
                    return Json(UploadStatus, "{}");
                }
                return Json(HttpStatusCode.OK, "{}");
            }

            private static HttpResponseMessage Json(HttpStatusCode status, string body) =>
                new(status) { Content = new StringContent(body, Encoding.UTF8, "application/json") };
        }

        private sealed class Reader : PlateReadingService
        {
            public readonly List<string[]> Runs = new();
            public int CheckCode;
            public int ReadCode;
            public Func<CancellationToken, Task>? During;

            public Reader(WorkerApiClient client, LocalVideoStorageService storage, WorkerConfig config)
                : base(config, client, storage)
            {
            }

            protected override async Task<(int ExitCode, string Stderr)> RunPythonAsync(
                string[] arguments, TimeSpan timeout, CancellationToken cancellationToken)
            {
                lock (Runs)
                {
                    Runs.Add(arguments);
                }
                if (arguments[0] == "--check")
                {
                    return (CheckCode, "no model");
                }
                Assert.Equal(Original, await File.ReadAllBytesAsync(arguments[0], cancellationToken));
                if (During != null)
                {
                    await During(cancellationToken);
                }
                if (ReadCode == 0)
                {
                    Directory.CreateDirectory(arguments[2]);
                    await File.WriteAllTextAsync(Path.Combine(arguments[2], "result.json"), Result, cancellationToken);
                    await File.WriteAllTextAsync(Path.Combine(arguments[2], "plate-1.jpg"), "picture", cancellationToken);
                }
                return (ReadCode, "AB12CD");
            }
        }

        private static WorkerApiClient Client(Backend backend)
        {
            var client = new WorkerApiClient(new HttpClient(backend));
            client.Initialize("http://localhost", "token");
            return client;
        }

        private Reader Make(Backend backend, WorkerConfig? config = null) => new(Client(backend), _storage,
            config ?? new WorkerConfig { WorkerId = "pc-1", BlurPython = "py", BlurModels = "models", BlurCudaLibraries = "cuda" });

        [Fact]
        public async Task ItSendsTheResultWithItsPicturesAndCleansUp()
        {
            var backend = new Backend(_videoId);
            var reader = Make(backend);

            Assert.True(await reader.ReadNextAsync(CancellationToken.None));

            var tool = new[] { "--models", "models", "--cuda-libraries", "cuda" };
            Assert.Equal(new[] { "--check" }.Concat(tool), reader.Runs[0]);
            Assert.Equal(tool, reader.Runs[1][3..]);
            Assert.Equal("claim-1", backend.Upload!["claim_id"]);
            Assert.Equal(Convert.ToHexString(SHA256.HashData(Original)).ToLowerInvariant(), backend.Upload["source_sha256"]);
            Assert.Equal(Result, backend.Upload["result"]);
            Assert.Equal("picture", backend.Upload["picture_1"]);
            Assert.False(Directory.Exists(_storage.GetPlateDirectory(_videoId)));
            Assert.False(await reader.ReadNextAsync(CancellationToken.None));
            Assert.Single(reader.Runs, run => run[0] == "--check");
        }

        [Theory]
        [InlineData(1, HttpStatusCode.OK, HttpStatusCode.OK, "unreadable")]
        [InlineData(9, HttpStatusCode.OK, HttpStatusCode.OK, "failed")]
        [InlineData(0, HttpStatusCode.NotFound, HttpStatusCode.OK, "download")]
        [InlineData(0, HttpStatusCode.OK, HttpStatusCode.Conflict, "failed")]
        public async Task AFailureIsReportedAsACodeAndCleansUp(
            int exitCode, HttpStatusCode download, HttpStatusCode upload, string code)
        {
            var backend = new Backend(_videoId) { DownloadStatus = download, UploadStatus = upload };
            var reader = Make(backend);
            reader.ReadCode = exitCode;

            Assert.False(await reader.ReadNextAsync(CancellationToken.None));

            Assert.Equal($"{{\"claim_id\":\"claim-1\",\"error\":\"{code}\"}}", backend.FailBody);
            Assert.False(Directory.Exists(_storage.GetPlateDirectory(_videoId)));
        }

        [Fact]
        public async Task ATimeoutAndAStopAreReportedToo()
        {
            var backend = new Backend(_videoId);
            var reader = Make(backend);
            reader.During = _ => throw new TimeoutException("x");
            Assert.False(await reader.ReadNextAsync(CancellationToken.None));
            Assert.Contains("too_long", backend.FailBody);

            backend.ClaimsLeft = 1;
            using var stop = new CancellationTokenSource();
            reader.During = token =>
            {
                stop.Cancel();
                return Task.Delay(Timeout.Infinite, token);
            };
            await Assert.ThrowsAnyAsync<OperationCanceledException>(() => reader.ReadNextAsync(stop.Token));
            Assert.Contains("failed", backend.FailBody);
            Assert.False(Directory.Exists(_storage.GetPlateDirectory(_videoId)));
        }

        [Fact]
        public async Task WithoutTheToolItNeverClaims()
        {
            var backend = new Backend(_videoId);
            var unset = Make(backend, new WorkerConfig { WorkerId = "pc-1" });
            Assert.False(await unset.ReadNextAsync(CancellationToken.None));
            Assert.Empty(unset.Runs);

            var broken = Make(backend);
            broken.CheckCode = 3;
            Assert.False(await broken.ReadNextAsync(CancellationToken.None));
            Assert.False(await broken.ReadNextAsync(CancellationToken.None));
            Assert.Single(broken.Runs);
            Assert.Empty(backend.Requests);
        }

        [Fact]
        public async Task AToolThatGoesMissingEndsTheClaims()
        {
            var backend = new Backend(_videoId) { ClaimsLeft = 5 };
            var reader = Make(backend);
            reader.ReadCode = 3;
            Assert.False(await reader.ReadNextAsync(CancellationToken.None));
            Assert.False(await reader.ReadNextAsync(CancellationToken.None));
            Assert.Equal(4, backend.ClaimsLeft);
        }

        [Fact]
        public async Task ABackendWithoutTheAddressIsNotAskedAgainAtOnce()
        {
            var backend = new Backend(_videoId) { ClaimStatus = HttpStatusCode.NotFound };
            var reader = Make(backend);
            Assert.False(await reader.ReadNextAsync(CancellationToken.None));
            Assert.False(await reader.ReadNextAsync(CancellationToken.None));
            Assert.Single(backend.Requests);
        }

        /// <summary>The copy service with a stand-in for visitor_copy.py.</summary>
        private sealed class Copies : VisitorCopyService
        {
            public Copies(WorkerApiClient client, LocalVideoStorageService storage, PlateReadingService reader)
                : base(new WorkerConfig { WorkerId = "pc-1" }, client, storage, TimeSpan.FromMilliseconds(5), reader)
            {
            }

            protected override async Task<(int ExitCode, string Stdout, string Stderr)> RunPythonAsync(
                string[] arguments, TimeSpan timeout, CancellationToken cancellationToken)
            {
                if (arguments[0] != "--check")
                {
                    await File.WriteAllTextAsync(arguments[2], "copy", cancellationToken);
                    await File.WriteAllTextAsync(arguments[4], "still", cancellationToken);
                }
                return (0, "{\"muted\": []}", "");
            }
        }

        [Theory]
        [InlineData(0)]
        [InlineData(3)]
        public async Task CopiesComeFirstAndGoOnWhenPlatesCannotBeRead(int checkCode)
        {
            var backend = new Backend(_videoId) { CopiesLeft = 2 };
            var reader = Make(backend);
            reader.CheckCode = checkCode;
            using var stop = new CancellationTokenSource(TimeSpan.FromSeconds(30));
            var loop = new Copies(Client(backend), _storage, reader).RunAsync(stop.Token);

            int Asked() { lock (backend.Requests) { return backend.Requests.Count(p => p.EndsWith("copies/claim/")); } }
            while (Asked() < 6 && !stop.IsCancellationRequested)
            {
                await Task.Delay(5);
            }
            stop.Cancel();
            await loop;

            var copies = backend.Requests.LastIndexOf($"/api/videos/worker/copies/{_videoId}/");
            var plates = backend.Requests.IndexOf("/api/videos/worker/plates/claim/");
            Assert.True(copies > 0);
            Assert.Equal(checkCode == 0, plates > copies);
            Assert.Equal(checkCode == 0, backend.Upload != null);
        }
    }
}
