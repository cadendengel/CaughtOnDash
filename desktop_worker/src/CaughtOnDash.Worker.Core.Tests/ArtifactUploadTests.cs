using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Net;
using System.Net.Http;
using System.Net.Http.Headers;
using System.Threading;
using System.Threading.Tasks;
using CaughtOnDash.Worker.Models;
using CaughtOnDash.Worker.Services;
using Xunit;

namespace CaughtOnDash.Worker.Core.Tests
{
    /// <summary>
    /// The job's artifact folder is deleted once it completes, so an image
    /// dropped because the backend was briefly throttling is gone for good.
    /// </summary>
    public sealed class ArtifactUploadTests : IDisposable
    {
        private static readonly byte[] ImageBytes = { 0xFF, 0xD8, 1, 2, 3, 0xFF, 0xD9 };

        /// <summary>Short enough that a test waiting it out costs nothing.</summary>
        private static readonly TimeSpan Short = TimeSpan.FromMilliseconds(10);

        private readonly string _path =
            Path.Combine(Path.GetTempPath(), $"artifact_{Guid.NewGuid():N}.jpg");

        public ArtifactUploadTests() => File.WriteAllBytes(_path, ImageBytes);

        public void Dispose() => File.Delete(_path);

        /// <summary>
        /// Answers from a script, and reads each body as it is sent: the request
        /// is disposed by the time the upload returns.
        /// </summary>
        private class StubHandler : HttpMessageHandler
        {
            private readonly Func<int, HttpResponseMessage> _respond;
            public readonly List<HttpContent> Contents = new();
            public readonly List<Dictionary<string, byte[]>> Bodies = new();

            public StubHandler(Func<int, HttpResponseMessage> respond)
            {
                _respond = respond;
            }

            protected override async Task<HttpResponseMessage> SendAsync(
                HttpRequestMessage request, CancellationToken cancellationToken)
            {
                var form = (MultipartFormDataContent)request.Content!;
                var parts = new Dictionary<string, byte[]>();
                foreach (var part in form)
                {
                    var name = part.Headers.ContentDisposition!.Name!.Trim('"');
                    parts[name] = await part.ReadAsByteArrayAsync(cancellationToken);
                }
                Contents.Add(form);
                Bodies.Add(parts);
                return _respond(Bodies.Count);
            }
        }

        private static HttpResponseMessage Ok() => new(HttpStatusCode.OK);

        private static HttpResponseMessage Throttled(HttpStatusCode status, TimeSpan retryAfter)
        {
            var response = new HttpResponseMessage(status);
            response.Headers.RetryAfter = new RetryConditionHeaderValue(retryAfter);
            return response;
        }

        private Task<bool> Upload(StubHandler handler, CancellationToken cancellationToken = default)
        {
            var client = new WorkerApiClient(new HttpClient(handler));
            client.Initialize("https://backend.example", "token");
            var artifact = new AnalysisArtifact
            {
                Path = _path,
                Kind = "plate_crop",
                Label = "ABC123",
                Width = 640,
                Height = 360,
                TSeconds = 1.5,
            };
            return client.UploadArtifact(Guid.NewGuid(), "worker-1", artifact, "detect-test", cancellationToken);
        }

        [Theory]
        [InlineData(HttpStatusCode.TooManyRequests)]
        [InlineData(HttpStatusCode.ServiceUnavailable)]
        public async Task AThrottledImageIsSentAgainAfterTheWait(HttpStatusCode status)
        {
            var handler = new StubHandler(
                call => call == 1 ? Throttled(status, TimeSpan.FromSeconds(1)) : Ok());
            var clock = Stopwatch.StartNew();

            Assert.True(await Upload(handler));

            Assert.True(clock.Elapsed >= TimeSpan.FromMilliseconds(900), $"Retried after only {clock.Elapsed}");
            Assert.Equal(2, handler.Bodies.Count);
            Assert.NotSame(handler.Contents[0], handler.Contents[1]);
            Assert.Equal(ImageBytes, handler.Bodies[1]["file"]);
            Assert.Equal(handler.Bodies[0].Keys.OrderBy(k => k), handler.Bodies[1].Keys.OrderBy(k => k));
            foreach (var (name, value) in handler.Bodies[0])
            {
                Assert.Equal(value, handler.Bodies[1][name]);
            }
        }

        [Fact]
        public async Task ItGivesUpAfterFourThrottledAttempts()
        {
            var handler = new StubHandler(_ => Throttled(HttpStatusCode.TooManyRequests, Short));

            Assert.False(await Upload(handler));

            Assert.Equal(4, handler.Bodies.Count);
        }

        [Fact]
        public async Task ARefusedImageIsNotSentAgain()
        {
            var handler = new StubHandler(_ => new HttpResponseMessage(HttpStatusCode.BadRequest));

            Assert.False(await Upload(handler));

            Assert.Single(handler.Bodies);
        }

        [Fact]
        public async Task CancellingDuringTheWaitCancels()
        {
            using var cancellation = new CancellationTokenSource();
            var handler = new StubHandler(_ =>
            {
                cancellation.CancelAfter(TimeSpan.FromMilliseconds(200));
                return Throttled(HttpStatusCode.TooManyRequests, TimeSpan.FromSeconds(60));
            });

            await Assert.ThrowsAnyAsync<OperationCanceledException>(
                () => Upload(handler, cancellation.Token));

            Assert.Single(handler.Bodies);
        }
    }
}
