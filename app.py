import os
import json
import subprocess
from flask import Flask, request, jsonify

app = Flask(__name__)


@app.route("/ping")
def ping():
    return jsonify({"status": "awake"})


@app.route("/resolve")
def resolve():
    tmdb_id = request.args.get("id")
    media_type = request.args.get("type", "movie")
    season = request.args.get("s", "1")
    episode = request.args.get("e", "1")

    if not tmdb_id:
        return jsonify({"error": "Missing id"}), 400

    cmd = ["python", "get_all_tmdb.py", tmdb_id, "--type", media_type]
    if media_type == "tv":
        cmd.extend(["--season", season, "--episode", episode])

    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        output = (result.stdout or "").strip()
        stderr = (result.stderr or "").strip()

        try:
            data = json.loads(output)
            if stderr:
                data["_stderr"] = stderr
            return jsonify(data), (200 if result.returncode == 0 else 502)
        except Exception:
            return jsonify({
                "error": "Resolver did not return valid JSON",
                "returncode": result.returncode,
                "raw": output,
                "stderr": stderr,
            }), 502
    except subprocess.TimeoutExpired as e:
        return jsonify({
            "error": "Timed out after 60s",
            "stdout_so_far": (e.stdout or "").strip() if isinstance(e.stdout, str) else (e.stdout.decode(errors="ignore").strip() if e.stdout else ""),
            "stderr_so_far": (e.stderr or "").strip() if isinstance(e.stderr, str) else (e.stderr.decode(errors="ignore").strip() if e.stderr else ""),
        }), 504
    except Exception as e:
        return jsonify({"error": str(e)}), 500


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)
