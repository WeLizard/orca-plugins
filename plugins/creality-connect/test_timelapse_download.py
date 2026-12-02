import http.server
import pathlib
import threading

import pytest

import creality_connect_driver as driver


class VideoServer(http.server.BaseHTTPRequestHandler):
    body = b"ftypmp4-test-video"
    seen = []

    def log_message(self, format, *args):
        pass

    def do_GET(self):
        type(self).seen.append(self.path)
        if self.path.endswith("redirect.mp4"):
            self.send_response(302)
            self.send_header("Location", "/downloads/video/followed.mp4")
            self.end_headers()
            return
        if self.path.endswith("large.mp4"):
            body = b"12345"
            self.send_response(200)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path.endswith("short.mp4"):
            self.send_response(200)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Content-Length", "12")
            self.end_headers()
            self.wfile.write(b"short")
            self.wfile.flush()
            self.close_connection = True
            return
        body = type(self).body
        self.send_response(200)
        self.send_header("Content-Type", "video/mp4")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture
def video_server():
    VideoServer.seen = []
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), VideoServer)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield "127.0.0.1:%d" % server.server_address[1]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def save_video(address, root, video_path="nested/print.mp4", is_current=lambda: True):
    return driver.download_timelapse(address, video_path, "Print.gcode", root,
                                     threading.Event(), is_current)


def test_video_stream_saves_in_plugin_timelapse_folder(video_server, tmp_path):
    saved = save_video(video_server, tmp_path)

    saved_path = pathlib.Path(saved)
    assert saved_path.parent == tmp_path / "timelapses"
    assert saved_path.read_bytes() == VideoServer.body
    assert saved_path.suffix == ".mp4"
    assert VideoServer.seen == ["/downloads/video/nested%2Fprint.mp4"]
    assert not list((tmp_path / "timelapses").glob("*.part"))


def test_download_rejects_redirect_without_following_it(video_server, tmp_path):
    with pytest.raises(driver.TimelapseDownloadError):
        save_video(video_server, tmp_path, "redirect.mp4")

    assert len(VideoServer.seen) == 1
    assert not (tmp_path / "timelapses").exists()


def test_download_rejects_content_length_over_limit_before_writing(video_server, tmp_path, monkeypatch):
    monkeypatch.setattr(driver, "_CC_MAX_TIMELAPSE_BYTES", 4)
    with pytest.raises(driver.TimelapseDownloadError):
        save_video(video_server, tmp_path, "large.mp4")

    assert not (tmp_path / "timelapses").exists()


def test_download_rejects_a_truncated_response_and_removes_partial_file(video_server, tmp_path):
    with pytest.raises(driver.TimelapseDownloadError):
        save_video(video_server, tmp_path, "short.mp4")

    assert not list((tmp_path / "timelapses").glob("*.part"))
    assert not list((tmp_path / "timelapses").glob("*.mp4"))


def test_download_stops_for_a_changed_connection_before_creating_storage(video_server, tmp_path):
    with pytest.raises(driver.TimelapseDownloadError):
        save_video(video_server, tmp_path, is_current=lambda: False)

    assert not (tmp_path / "timelapses").exists()
    assert VideoServer.seen == []


@pytest.mark.parametrize("video_path", ["../private.mp4", "/root.mp4", "nested//video.mp4", "nested/./video.mp4"])
def test_download_rejects_paths_outside_the_video_folder(video_server, tmp_path, video_path):
    with pytest.raises(driver.TimelapseDownloadError):
        save_video(video_server, tmp_path, video_path)

    assert VideoServer.seen == []
