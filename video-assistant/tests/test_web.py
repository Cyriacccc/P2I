
import io
import time

import app.web as web


def wait_for_job(client, status_url, timeout=10):
    """Interroge le suivi jusqu'à la fin de la tâche."""
    deadline = time.time() + timeout

    while time.time() < deadline:
        data = client.get(status_url).get_json()

        if data["status"] in {"completed", "failed", "cancelled"}:
            return data

        time.sleep(0.05)

    raise AssertionError("La tâche ne s'est pas terminée à temps.")


def setup_test_app(tmp_path, monkeypatch):
    """Prépare une application isolée pour les tests."""
    upload_dir = tmp_path / "uploads"
    output_dir = tmp_path / "outputs"

    upload_dir.mkdir()
    output_dir.mkdir()

    monkeypatch.setattr(web, "UPLOAD_DIR", upload_dir)
    monkeypatch.setattr(web, "OUTPUT_DIR", output_dir)

    web.app.config.update(
        TESTING=True,
        MAX_CONTENT_LENGTH=500 * 1024 * 1024,
    )

    return web.app.test_client(), output_dir


def test_homepage(monkeypatch, tmp_path):
    client, _ = setup_test_app(tmp_path, monkeypatch)

    response = client.get("/")

    assert response.status_code == 200


def test_rejects_missing_video(monkeypatch, tmp_path):
    client, _ = setup_test_app(tmp_path, monkeypatch)

    response = client.post("/api/generate")

    assert response.status_code == 400


def test_rejects_invalid_extension(monkeypatch, tmp_path):
    client, _ = setup_test_app(tmp_path, monkeypatch)

    response = client.post(
        "/api/generate",
        data={
            "video": (
                io.BytesIO(b"not a video"),
                "document.txt",
            )
        },
        content_type="multipart/form-data",
    )

    assert response.status_code == 400


def test_generates_and_serves_video(
    monkeypatch, tmp_path
):
    client, output_dir = setup_test_app(
        tmp_path, monkeypatch
    )


    def fake_analyze_video(
        video_path,
        output_name="best_of.mp4",
        artifacts_dir=None,
        **kwargs,
    ):
        result = output_dir / output_name
        result.write_bytes(b"fake mp4 content")
        return str(result)


    monkeypatch.setattr(
        web, "analyze_video", fake_analyze_video
    )

    response = client.post(
        "/api/generate",
        data={
            "video": (
                io.BytesIO(b"fake input"),
                "test.mp4",
            )
        },
        content_type="multipart/form-data",
    )

    assert response.status_code == 202

    data = response.get_json()
    assert data["success"] is True

    data = wait_for_job(client, data["status_url"])
    assert data["status"] == "completed"

    preview = client.get(data["preview_url"])
    assert preview.status_code == 200
    assert preview.data == b"fake mp4 content"

    download = client.get(data["download_url"])
    assert download.status_code == 200
    assert "attachment" in download.headers.get(
        "Content-Disposition", ""
    )


def test_handles_analysis_error(
    monkeypatch, tmp_path
):
    client, _ = setup_test_app(tmp_path, monkeypatch)

    def failing_analysis(*args, **kwargs):
        raise RuntimeError("Simulated failure")

    monkeypatch.setattr(
        web, "analyze_video", failing_analysis
    )

    response = client.post(
        "/api/generate",
        data={
            "video": (
                io.BytesIO(b"fake input"),
                "test.mp4",
            )
        },
        content_type="multipart/form-data",
    )

    assert response.status_code == 202

    data = wait_for_job(client, response.get_json()["status_url"])
    assert data["status"] == "failed"
    assert "Simulated failure" in data["message"]


def test_interrupted_job_is_reported_as_failed(monkeypatch, tmp_path):
    client, _ = setup_test_app(tmp_path, monkeypatch)

    web.write_job("abc123", {"status": "processing", "message": "..."})
    web.mark_interrupted_jobs()

    data = client.get("/api/status/abc123").get_json()
    assert data["status"] == "failed"


def post_video(client):
    return client.post(
        "/api/generate",
        data={"video": (io.BytesIO(b"fake input"), "test.mp4")},
        content_type="multipart/form-data",
    )


def test_completed_job_lists_analysis_images(monkeypatch, tmp_path):
    client, output_dir = setup_test_app(tmp_path, monkeypatch)

    def fake_analyze_video(video_path, output_name, artifacts_dir, **kwargs):
        artifacts_dir.mkdir(parents=True, exist_ok=True)
        (artifacts_dir / "combined_plot.png").write_bytes(b"png")
        result = output_dir / output_name
        result.write_bytes(b"mp4")
        return str(result)

    monkeypatch.setattr(web, "analyze_video", fake_analyze_video)

    data = wait_for_job(client, post_video(client).get_json()["status_url"])

    assert data["status"] == "completed"
    assert [a["title"] for a in data["artifacts"]] == [
        "Score fusionné audio + vidéo"
    ]

    image = client.get(data["artifacts"][0]["url"])
    assert image.status_code == 200
    assert image.data == b"png"


def test_artifact_route_only_serves_known_files(monkeypatch, tmp_path):
    client, _ = setup_test_app(tmp_path, monkeypatch)

    assert client.get("/api/artifact/abc123/secret.txt").status_code == 400
    assert client.get("/api/artifact/abc123/thumbnail.png").status_code == 404


def test_job_can_be_cancelled(monkeypatch, tmp_path):
    client, _ = setup_test_app(tmp_path, monkeypatch)

    def slow_analysis(*args, progress_callback, **kwargs):
        # Signale sa progression jusqu'à être interrompu par l'annulation
        for percent in range(1000):
            progress_callback("Analyse du mouvement...", percent % 100)
            time.sleep(0.01)

        raise AssertionError("L'annulation n'a pas interrompu l'analyse.")

    monkeypatch.setattr(web, "analyze_video", slow_analysis)

    started = post_video(client).get_json()
    time.sleep(0.1)

    response = client.post(started["cancel_url"])
    assert response.status_code in (200, 202)

    data = wait_for_job(client, started["status_url"])
    assert data["status"] == "cancelled"


def test_queue_position_is_reported(monkeypatch, tmp_path):
    client, _ = setup_test_app(tmp_path, monkeypatch)

    web.write_job("first", {"status": "processing", "created_at": 1})
    web.write_job("second", {"status": "queued", "created_at": 2})
    web.write_job("third", {"status": "queued", "created_at": 3})

    data = client.get("/api/status/third").get_json()

    assert data["queue_position"] == 2
    assert "2 vidéos avant la tienne" in data["message"]


def test_rejects_too_long_video(monkeypatch, tmp_path):
    client, _ = setup_test_app(tmp_path, monkeypatch)

    monkeypatch.setattr(web, "MAX_VIDEO_DURATION", 600)
    monkeypatch.setattr(web, "read_video_metadata", lambda path: (30.0, 30 * 700))

    response = post_video(client)

    assert response.status_code == 400
    assert "durée maximale" in response.get_json()["error"]


def test_password_protects_the_site(monkeypatch, tmp_path):
    client, _ = setup_test_app(tmp_path, monkeypatch)

    monkeypatch.setattr(web, "APP_PASSWORD", "secret")

    assert client.get("/").status_code == 401

    response = client.get("/", auth=("frame", "secret"))
    assert response.status_code == 200


def test_rejects_inconsistent_durations(monkeypatch, tmp_path):
    client, _ = setup_test_app(tmp_path, monkeypatch)

    response = client.post(
        "/api/generate",
        data={
            "video": (io.BytesIO(b"fake input"), "test.mp4"),
            "min_bestof_duration": "90",
            "max_bestof_duration": "30",
        },
        content_type="multipart/form-data",
    )

    assert response.status_code == 400


def test_favicon(monkeypatch, tmp_path):
    client, _ = setup_test_app(tmp_path, monkeypatch)

    response = client.get("/favicon.ico")

    assert response.status_code == 200
    assert response.mimetype == "image/svg+xml"


def make_completed_job(output_dir, upload_dir, job_id="job42"):
    """Tâche terminée avec sa vidéo source gardée et son plan."""
    (upload_dir / f"{job_id}.mp4").write_bytes(b"source")
    (output_dir / f"{job_id}.mp4").write_bytes(b"old cut")

    web.write_job(job_id, {
        "status": "completed",
        "created_at": 1,
        "plan": {
            "video_duration": 60,
            "has_audio": True,
            "candidates": [
                {"start": 1.0, "end": 3.0, "selected": True, "score": 0.5},
                {"start": 10.0, "end": 12.0, "selected": False, "score": 0.4},
            ],
        },
    })
    return job_id


def test_reexport_with_manual_selection(monkeypatch, tmp_path):
    client, output_dir = setup_test_app(tmp_path, monkeypatch)
    job_id = make_completed_job(output_dir, web.UPLOAD_DIR)

    calls = []

    def fake_export(source, segments, output_name, fps, has_audio,
                    progress_callback, output_format):
        calls.append((segments, fps, output_format))
        progress_callback(0.5)
        (output_dir / output_name).write_bytes(b"new cut")

    monkeypatch.setattr(web, "export_best_of", fake_export)

    response = client.post(
        f"/api/reexport/{job_id}",
        json={"segments": [[10, 12], [1, 3]], "output_format": "square"},
    )
    assert response.status_code == 202

    data = wait_for_job(client, response.get_json()["status_url"])

    assert data["status"] == "completed"
    assert calls == [([(1.0, 3.0), (10.0, 12.0)], 1.0, "square")]
    assert [c["selected"] for c in data["plan"]["candidates"]] == [True, True]
    assert client.get(data["preview_url"]).data == b"new cut"


def test_reexport_rejects_invalid_segments(monkeypatch, tmp_path):
    client, output_dir = setup_test_app(tmp_path, monkeypatch)
    job_id = make_completed_job(output_dir, web.UPLOAD_DIR)

    for segments in ([], [[5, 2]], [[0, 100]], [[1, 5], [4, 8]], [["a", 2]]):
        response = client.post(f"/api/reexport/{job_id}", json={"segments": segments})
        assert response.status_code == 400, segments


def test_reexport_needs_the_source_video(monkeypatch, tmp_path):
    client, output_dir = setup_test_app(tmp_path, monkeypatch)
    job_id = make_completed_job(output_dir, web.UPLOAD_DIR)

    (web.UPLOAD_DIR / f"{job_id}.mp4").unlink()

    response = client.post(f"/api/reexport/{job_id}", json={"segments": [[1, 3]]})
    assert response.status_code == 410


def test_source_video_is_kept_after_success(monkeypatch, tmp_path):
    client, output_dir = setup_test_app(tmp_path, monkeypatch)

    def fake_analyze_video(video_path, output_name, **kwargs):
        result = output_dir / output_name
        result.write_bytes(b"mp4")
        return str(result)

    monkeypatch.setattr(web, "analyze_video", fake_analyze_video)

    started = post_video(client).get_json()
    wait_for_job(client, started["status_url"])

    assert web.source_path(started["job_id"]) is not None


def test_rejects_unknown_output_format(monkeypatch, tmp_path):
    client, _ = setup_test_app(tmp_path, monkeypatch)

    response = client.post(
        "/api/generate",
        data={
            "video": (io.BytesIO(b"fake input"), "test.mp4"),
            "output_format": "panorama",
        },
        content_type="multipart/form-data",
    )

    assert response.status_code == 400


def test_reexport_keeps_adjusted_clip_bounds(monkeypatch, tmp_path):
    client, output_dir = setup_test_app(tmp_path, monkeypatch)
    job_id = make_completed_job(output_dir, web.UPLOAD_DIR)

    def fake_export(source, segments, output_name, **kwargs):
        (output_dir / output_name).write_bytes(b"new cut")

    monkeypatch.setattr(web, "export_best_of", fake_export)

    candidates = [
        {"start": 0.5, "end": 3.5, "selected": True, "score": 0.5},
        {"start": 10.0, "end": 12.0, "selected": False, "score": 0.4},
    ]

    response = client.post(
        f"/api/reexport/{job_id}",
        json={"segments": [[0.5, 3.5]], "candidates": candidates},
    )
    data = wait_for_job(client, response.get_json()["status_url"])

    assert data["plan"]["candidates"][0]["start"] == 0.5
    assert data["plan"]["candidates"][0]["end"] == 3.5
    assert [c["selected"] for c in data["plan"]["candidates"]] == [True, False]


def test_source_video_route(monkeypatch, tmp_path):
    client, output_dir = setup_test_app(tmp_path, monkeypatch)
    job_id = make_completed_job(output_dir, web.UPLOAD_DIR)

    assert client.get(f"/api/source/{job_id}").data == b"source"
    assert client.get("/api/source/unknown1").status_code == 404


def test_healthz(monkeypatch, tmp_path):
    client, _ = setup_test_app(tmp_path, monkeypatch)

    response = client.get("/healthz")

    assert response.status_code == 200
    assert response.get_json()["status"] == "ok"
