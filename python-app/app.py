import os
import time
import socket
from concurrent.futures import ThreadPoolExecutor
from flask import Flask, jsonify, request
import requests

app = Flask(__name__)

APP_VERSION = "1.0"


def count_primes_for_duration(duration_seconds):
    start_time = time.time()
    count = 0
    num = 2
    while time.time() - start_time < duration_seconds:
        is_prime = True
        for i in range(2, int(num ** 0.5) + 1):
            if num % i == 0:
                is_prime = False
                break
        if is_prime:
            count += 1
        num += 1
    elapsed = round(time.time() - start_time, 2)
    return count, elapsed


@app.route("/api/message", methods=["GET"])
def api_message():
    return jsonify({
        "message": "Hello from Python!",
        "application": "Kubernetes homework"
    })


@app.route("/api/info", methods=["GET"])
def api_info():
    return jsonify({
        "hostname": socket.gethostname(),
        "version": APP_VERSION
    })


@app.route("/api/compute", methods=["GET"])
def api_compute():
    try:
        seconds = float(request.args.get("seconds", 5))
    except ValueError:
        seconds = 5.0

    seconds = max(0.1, min(seconds, 15.0))

    result, elapsed = count_primes_for_duration(seconds)
    return jsonify({
        "hostname": socket.gethostname(),
        "execution_time": elapsed,
        "calculation": "prime numbers",
        "result": result
    })


@app.route("/health", methods=["GET"])
def health():
    return jsonify({"status": "healthy"}), 200


def send_single_request(url, duration):
    try:
        resp = requests.get(f"{url}/api/compute", params={"seconds": duration}, timeout=30)
        print(f"[LOAD-GEN] Status: {resp.status_code} | Response: {resp.text.strip()}", flush=True)
    except Exception as e:
        print(f"[LOAD-GEN] Connection error: {e}", flush=True)


def run_load_generator():
    backend_url = os.environ.get("BACKEND_URL", "http://python-backend:8080")
    request_interval = float(os.environ.get("REQUEST_INTERVAL", "1"))
    compute_duration = float(os.environ.get("COMPUTE_DURATION", "5"))
    concurrent_requests = int(os.environ.get("CONCURRENT_REQUESTS", "3"))

    print(
        f"[LOAD-GEN] Starting with BACKEND_URL={backend_url}, "
        f"REQUEST_INTERVAL={request_interval}s, "
        f"COMPUTE_DURATION={compute_duration}s, "
        f"CONCURRENT_REQUESTS={concurrent_requests}",
        flush=True
    )

    with ThreadPoolExecutor(max_workers=concurrent_requests) as executor:
        while True:
            futures = [
                executor.submit(send_single_request, backend_url, compute_duration)
                for _ in range(concurrent_requests)
            ]
            for f in futures:
                f.result()
            time.sleep(request_interval)


if __name__ == "__main__":
    mode = os.environ.get("APP_MODE", "server").strip().lower()
    if mode == "load-generator":
        run_load_generator()
    else:
        app.run(host="0.0.0.0", port=5000, threaded=True)
