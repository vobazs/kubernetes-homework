# Multi-Component Cloud Native Application (Kubernetes & Helm Homework)

## 1. Application Overview

This project implements, containerizes, and deploys a two-tier cloud-native web application on Kubernetes, complete with automated load generation, Horizontal Pod Autoscaling (HPA), resource management, fault tolerance, and Helm packaging.

The application consists of three Kubernetes workloads running in the `bxtq84` namespace:
* **Nginx Frontend (`nginx-frontend`):** Serves a static HTML user interface and acts as a reverse proxy, forwarding `/api/*` and `/health` requests to the Python backend via Kubernetes Service DNS. Exposed externally via a `NodePort` Service.
* **Python Backend (`python-backend`):** A Flask-based HTTP API providing four endpoints (`/api/message`, `/api/info`, `/api/compute`, `/health`). Initially runs with 2 replicas and scales automatically between 2 and 5 replicas based on CPU utilization. Exposed internally via a `ClusterIP` Service.
* **Python Load Generator (`python-load-generator`):** Runs from the **same Docker image** as the backend using `APP_MODE=load-generator`. Periodically sends concurrent HTTP requests to `/api/compute` on the backend Service, controlled entirely via a `ConfigMap`.

---

## 2. Architecture

```mermaid
flowchart TD
    Client["Browser / HTTP Client"] -->|"HTTP :31459 (NodePort)"| NginxSvc["Service: nginx-frontend\n(NodePort :80 -> :31459)"]
    NginxSvc --> NginxPod["Deployment: nginx-frontend\n(1 replica)"]
    NginxCM["ConfigMap: nginx-config\n(nginx.conf, index.html)"] -.->|mounted volume| NginxPod

    NginxPod -->|"HTTP via Service DNS\nhttp://python-backend:8080"| PySvc["Service: python-backend\n(ClusterIP :8080 -> :5000)"]
    LoadGenPod["Deployment: python-load-generator\n(1 replica, APP_MODE=load-generator)"] -->|"HTTP via Service DNS\nhttp://python-backend:8080/api/compute"| PySvc
    LoadGenCM["ConfigMap: load-generator-config"] -.->|envFrom| LoadGenPod

    PySvc --> PyPods["Deployment: python-backend\n(2-5 replicas, APP_MODE=server)"]
    HPA["HPA: python-hpa\n(min: 2, max: 5, target CPU: 50%)"] -.->|scales| PyPods
```

All components reside inside the `bxtq84` namespace. Both Nginx and the load generator communicate strictly with the `python-backend` Service DNS name (`http://python-backend:8080`), never with hardcoded Pod IP addresses.

---

## 3. Docker Image Creation

Both the Python backend and the load generator share a single Docker image built from `python-app/Dockerfile`. The runtime behavior is selected via the `APP_MODE` environment variable (`server` or `load-generator`).

### Build and Push Image (v1.0)
```bash
cd python-app
docker build -t vobazs/python-homework:1.0 .
docker push vobazs/python-homework:1.0
```

### Build Updated Image for Rolling Update Test (v2.0)
After modifying the JSON response of `/api/message` in `python-app/app.py`:
```bash
docker build -t vobazs/python-homework:2.0 .
docker push vobazs/python-homework:2.0
```

---

## 4. Kubernetes Deployment (Raw Manifests)

Create the namespace and apply all raw manifests located in the `k8s/` directory:

```bash
kubectl create namespace bxtq84
kubectl apply -f k8s/
```

Verify that all Pods, Services, ConfigMaps, and the HPA are running:
```bash
kubectl get all -n bxtq84
kubectl get hpa -n bxtq84
```

Access the application in a browser or via `curl`:
```bash
curl http://TODO_NODE_IP:31459/
curl http://TODO_NODE_IP:31459/api/message
curl http://TODO_NODE_IP:31459/api/info
curl "http://TODO_NODE_IP:31459/api/compute?seconds=3"
```

---

## 5. Load Generation

The load generator is deployed as a separate Deployment (`python-load-generator`) running the same container image with `APP_MODE=load-generator`. It uses Python's `requests` library and `concurrent.futures.ThreadPoolExecutor` to send concurrent requests to `/api/compute`.

All workload parameters are externalized in `load-generator-config` ConfigMap and injected via `envFrom`:

| Parameter | Description | Initial Value |
| :--- | :--- | :--- |
| `BACKEND_URL` | Internal Kubernetes Service URL of the Python backend | `http://python-backend:8080` |
| `REQUEST_INTERVAL` | Delay between request batches (seconds) | `1` |
| `COMPUTE_DURATION` | Duration of each CPU calculation request (seconds) | `5` |
| `CONCURRENT_REQUESTS` | Number of parallel requests sent per batch | `3` |

### Load Experiments
Because environment variables sourced from a ConfigMap are not dynamically reloaded in running containers, the Deployment is restarted after every ConfigMap change (`kubectl rollout restart deployment/python-load-generator -n bxtq84`):

* **Low Load:** `REQUEST_INTERVAL=5`, `COMPUTE_DURATION=1`, `CONCURRENT_REQUESTS=1` → Low CPU usage, backend stays at 2 replicas. 
* **Medium Load:** `REQUEST_INTERVAL=1`, `COMPUTE_DURATION=5`, `CONCURRENT_REQUESTS=3` → Moderate CPU increase. 
* **High Load:** `REQUEST_INTERVAL=1`, `COMPUTE_DURATION=10`, `CONCURRENT_REQUESTS=10` → High CPU usage exceeding 50% of requested CPU, triggering HPA scale-up. 

---

## 6. Resource Management

All three Deployments explicitly define CPU and memory requests and limits:

| Component | CPU Request | CPU Limit | Memory Request | Memory Limit |
| :--- | :--- | :--- | :--- | :--- |
| `python-backend` | `100m` | `500m` | `128Mi` | `256Mi` |
| `nginx-frontend` | `50m` | `250m` | `64Mi` | `128Mi` |
| `python-load-generator` | `50m` | `200m` | `64Mi` | `128Mi` |

Resource consumption is monitored with `kubectl top pods -n bxtq84` and `kubectl top nodes`.

### Key Concepts
1. **Difference between CPU requests and CPU limits:** A **request** is the minimum amount of CPU guaranteed to a container and is used by the Kubernetes scheduler to decide which node can fit the Pod. A **limit** is the hard upper ceiling on how much CPU the container is allowed to use.
2. **Exceeding the CPU limit:** CPU is a compressible resource. If a container tries to use more CPU than its limit, the Linux kernel (via cgroups) **throttles** the container's CPU time. The container slows down, but it is **not** terminated.
3. **Exceeding the memory limit:** Memory is an incompressible resource. If a container exceeds its memory limit, the kernel's Out-Of-Memory (OOM) killer terminates the container process (`OOMKilled`, exit code `137`), and Kubernetes restarts the container according to its restart policy.
4. **Why CPU requests are important for HPA:** HPA calculates percentage-based CPU utilization relative to the container's **CPU request** (`current CPU usage / CPU request * 100%`). Without a defined CPU request, HPA cannot compute utilization percentages and will fail to scale.
5. **Highest CPU consumer during high load:** The **`python-backend`** Pods consume the most CPU because they execute the CPU-intensive prime number calculations, whereas Nginx only proxies traffic and the load generator mostly waits on network I/O.

---

## 7. Horizontal Pod Autoscaling (HPA)

The `python-hpa` resource (`autoscaling/v2`) monitors `python-backend` and maintains between **2** (`minReplicas`) and **5** (`maxReplicas`) replicas, targeting **50% average CPU utilization**.

### Relationship Between CPU Requests, Utilization, and HPA Scaling
Each `python-backend` Pod requests `100m` CPU. A 50% utilization target corresponds to `50m` average CPU usage per Pod. When the load generator drives actual CPU consumption well above `50m` per Pod (e.g., `250m`, which is 250% of the `100m` request), HPA calculates the desired replica count using:

`desiredReplicas = ceil[ currentReplicas * ( currentMetricValue / desiredMetricValue ) ]`

HPA scales the Deployment up (capped at `maxReplicas: 5`). Once load is reduced and average CPU usage drops below 50%, HPA waits for its stabilization window (default 5 minutes) to prevent flapping, then gradually scales the Deployment back down to `minReplicas: 2`.

---

## 8. Fault Tolerance and Application Recovery

Manual Pod deletion tests were performed on both `python-backend` and `nginx-frontend`:
* Deleting one `python-backend` Pod caused Kubernetes to immediately spin up a replacement Pod while the remaining replica continued serving requests without downtime.
* Deleting the single `nginx-frontend` Pod caused Kubernetes to recreate it automatically, restoring frontend access within seconds.

### Key Concepts
* **Role of a Deployment:** Declaratively manages the desired state of an application (image version, replica count, rolling updates, rollbacks) by creating and managing ReplicaSets.
* **Role of a ReplicaSet:** Continuously ensures that the exact specified number of identical Pod replicas are running at any given time.
* **Role of a Service:** Provides a stable virtual IP address, DNS name, and load balancing across a dynamic set of Pods selected by labels, decoupling clients from ephemeral Pod IPs.
* **Why deleting a Pod does not permanently break the application:** Pods are ephemeral. When a Pod is deleted, the ReplicaSet controller detects that the current count is below the desired count and immediately schedules a new Pod. The Service automatically updates its endpoints to route traffic only to healthy, ready Pods.
* **Effect on HPA replica count when a Python Pod is deleted:** Deleting a Pod does **not** change the HPA's desired replica count (unless remaining Pods experience a sustained CPU spike that triggers scale-up). The ReplicaSet immediately recreates the deleted Pod to match the target replica count set by the HPA.

---

## 9. Helm Chart and Automated Deployment

All Kubernetes resources are packaged into a parameterized Helm chart located in `helm/webapp/`, with all required settings configurable via `values.yaml`.

### Validation & Rendering
```bash
helm lint ./helm/webapp
helm template webapp ./helm/webapp --namespace bxtq84
```

### Install / Upgrade via Script
```bash
chmod +x deploy.sh
./deploy.sh
```
The script checks for Helm, executes `helm upgrade --install webapp ./helm/webapp --namespace bxtq84 --create-namespace`, and prints the release status.

### Inspect Release
```bash
helm list -n bxtq84
helm status webapp -n bxtq84
helm get values webapp -n bxtq84
```

### Uninstall
```bash
helm uninstall webapp -n bxtq84
```
**What is removed and what happens to the namespace:** `helm uninstall` removes all Kubernetes resources managed by the chart (all Deployments, Services, ConfigMaps, and the HPA) along with the Helm release metadata. However, **Helm does not delete the namespace itself** (`bxtq84` remains intact even if it was created with `--create-namespace`), allowing the application to be cleanly redeployed anytime using `./deploy.sh`.

---

## 10. Test Results

### 10.1 Working Nginx Frontend & Backend Communication (Tests 1, 2, 4)
TODO
![Nginx Frontend]()

### 10.2 Load Balancing Across Backend Replicas (Tests 3, 5)
Repeated calls to `/api/info` returning different Pod hostnames:
```text
TODO
```

### 10.3 Resource Consumption Under Load (Tests 6, 7)
Output of `kubectl top pods -n bxtq84` and `kubectl top nodes` during low, medium, and high load:
```text
TODO
```

### 10.4 HPA Scale-Up (Test 8)
Output showing scaling from 2 up to 5 replicas:
```text
TODO
```

### 10.5 HPA Scale-Down (Test 9)
Output showing the Python backend returning to 2 replicas after reducing load:
```text
TODO
```

### 10.6 Fault Tolerance & Updates (Tests 10, 11, 12, 13)
Terminal outputs demonstrating Pod recovery after deletion, Nginx ConfigMap update, and Python v2.0 rolling update:
```text
TODO
```

### 10.7 Helm Installation, Upgrade & Uninstall (Tests 14, 15, 16)
Terminal output of `./deploy.sh`, `helm list`, configuration upgrade, and `helm uninstall`:
```text
TODO
```