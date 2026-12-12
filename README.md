# Kubernetes Homework - Two-Tier Web Application

## 1. Application Overview

This project is a two-tier web application running on Kubernetes in the `bxtq84` namespace.

Components:
* **Nginx Frontend (`nginx-frontend`):** Serves a simple HTML page and forwards API requests (`/api/*`, `/health`) to the Python backend. Accessible from outside via a `NodePort` Service.
* **Python Backend (`python-backend`):** A Flask API with four endpoints (`/api/message`, `/api/info`, `/api/compute`, `/health`). Starts with 2 replicas and scales between 2 and 5 replicas using HPA. Accessible inside the cluster via a `ClusterIP` Service.
* **Python Load Generator (`python-load-generator`):** Uses the same Docker image as the backend (`APP_MODE=load-generator`). Sends requests to `/api/compute` to create CPU load. Its settings come from a `ConfigMap`.

## 2. Architecture

```mermaid
flowchart TD
    User["Browser / Client"] -->|"NodePort :31459"| NginxSvc["nginx-frontend Service (NodePort)"]
    NginxSvc --> Nginx["nginx-frontend (1 replica)"]
    NginxCM["nginx-config ConfigMap"] -.-> Nginx

    Nginx -->|"http://python-backend:8080"| PySvc["python-backend Service (ClusterIP)"]
    LoadGen["python-load-generator (1 replica)"] -->|"http://python-backend:8080/api/compute"| PySvc
    LoadGenCM["load-generator-config ConfigMap"] -.-> LoadGen

    PySvc --> Py["python-backend (2-5 replicas)"]
    HPA["python-hpa (CPU target: 50%)"] -.-> Py
```

All components run in the `bxtq84` namespace. Both Nginx and the load generator talk to the Python backend using its Kubernetes Service DNS name (`python-backend:8080`).

## 3. Docker Image Creation

One Docker image is used for both the backend (`APP_MODE=server`) and the load generator (`APP_MODE=load-generator`).

Build and push version 1.0:
```bash
cd python-app
docker build -t vobazs/python-homework:1.0 .
docker push vobazs/python-homework:1.0
```

Build version 2.0 for the rolling update test (after changing `/api/message` in `app.py`):
```bash
docker build -t vobazs/python-homework:2.0 .
docker push vobazs/python-homework:2.0
```

## 4. Kubernetes Deployment

Create the namespace and apply the manifests from the `k8s/` folder:
```bash
kubectl create namespace bxtq84
kubectl apply -f k8s/
kubectl get all -n bxtq84
```

Test the endpoints:
```bash
curl http://<KUBERNETES-NODE-IP>:31459/
curl http://<KUBERNETES-NODE-IP>:31459/api/message
curl http://<KUBERNETES-NODE-IP>:31459/api/info
curl "http://<KUBERNETES-NODE-IP>:31459/api/compute?seconds=3"
```

## 5. Load Generation

The load generator sends parallel HTTP requests to `/api/compute` using `requests` and `ThreadPoolExecutor`. Its parameters are stored in `load-generator-config`:

| Parameter | Description | Initial Value |
| :--- | :--- | :--- |
| `BACKEND_URL` | Python backend Service URL | `http://python-backend:8080` |
| `REQUEST_INTERVAL` | Wait time between batches (seconds) | `1` |
| `COMPUTE_DURATION` | Calculation time per request (seconds) | `5` |
| `CONCURRENT_REQUESTS` | Parallel requests per batch | `3` |

After changing the ConfigMap, restart the deployment so the new values take effect:
```bash
kubectl rollout restart deployment/python-load-generator -n bxtq84
```

Experiments:
* **Low load:** `REQUEST_INTERVAL=5`, `COMPUTE_DURATION=1`, `CONCURRENT_REQUESTS=1`
* **Medium load:** `REQUEST_INTERVAL=1`, `COMPUTE_DURATION=5`, `CONCURRENT_REQUESTS=3`
* **High load:** `REQUEST_INTERVAL=1`, `COMPUTE_DURATION=10`, `CONCURRENT_REQUESTS=10`

## 6. Resource Management

| Component | CPU Request | CPU Limit | Memory Request | Memory Limit |
| :--- | :--- | :--- | :--- | :--- |
| `python-backend` | `100m` | `500m` | `128Mi` | `256Mi` |
| `nginx-frontend` | `50m` | `250m` | `64Mi` | `128Mi` |
| `python-load-generator` | `50m` | `200m` | `64Mi` | `128Mi` |

Monitoring commands: `kubectl top pods -n bxtq84` and `kubectl top nodes`.

* **CPU requests vs. limits:** A request is the minimum CPU guaranteed to a container (used to place the Pod on a node). A limit is the maximum CPU the container can use.
* **Exceeding the CPU limit:** The container is slowed down (throttled), but it is not stopped or restarted.
* **Exceeding the memory limit:** The container is killed (`OOMKilled`) and Kubernetes restarts it.
* **Why CPU requests matter for HPA:** HPA calculates CPU usage as a percentage of the CPU request. Without a CPU request, HPA cannot calculate utilization and will not scale.
* **Highest CPU consumer:** `python-backend` uses the most CPU during high load because it runs the prime number calculations.

## 7. Horizontal Pod Autoscaling (HPA)

`python-hpa` (`autoscaling/v2`) scales `python-backend` between **2** and **5** replicas with a target of **50%** average CPU utilization.

**How CPU requests, utilization, and HPA work together:**
Each backend Pod requests `100m` CPU, so 50% target means `50m` average CPU per Pod. When high load pushes CPU usage above 50%, HPA adds more Pods (up to 5) to share the load. When the load drops below 50%, HPA waits a few minutes to be sure the load stays low, then scales back down to 2 replicas.

## 8. Fault Tolerance

Deleting a `python-backend` Pod or the `nginx-frontend` Pod manually causes Kubernetes to automatically create a replacement Pod. The backend stays available during deletion because of the second replica.

* **Deployment:** Manages the application state, replica count, and updates by controlling ReplicaSets.
* **ReplicaSet:** Makes sure the required number of Pod copies are always running.
* **Service:** Gives a fixed internal DNS name and IP address and sends traffic to healthy Pods.
* **Why deleting a Pod does not break the app:** The ReplicaSet notices a Pod is missing and immediately starts a new one. The Service only sends traffic to ready Pods.
* **Effect on HPA when a Python Pod is deleted:** The HPA target replica count stays the same. The ReplicaSet simply recreates the deleted Pod to keep the current target count.

## 9. Helm

All Kubernetes resources are packaged in `helm/webapp/` and configured through `values.yaml`.

Validate and check templates:
```bash
helm lint ./helm/webapp
helm template webapp ./helm/webapp --namespace bxtq84
```

Install or upgrade using the script:
```bash
chmod +x deploy.sh
./deploy.sh
```

Check release status:
```bash
helm list -n bxtq84
helm status webapp -n bxtq84
helm get values webapp -n bxtq84
```

Uninstall:
```bash
helm uninstall webapp -n bxtq84
```

**What happens on uninstall:** `helm uninstall` removes all resources created by the chart (Deployments, Services, ConfigMaps, HPA). The `bxtq84` namespace is **not** deleted, so the app can be installed again anytime with `./deploy.sh`.

## 10. Test Results

### 10.1 Nginx Frontend and Backend Communication
!TODO
![Nginx Frontend](screenshots/01-nginx-frontend.png)

### 10.2 Different Backend Hostnames (`/api/info`)
```text
!TODO
```

### 10.3 CPU Consumption Under Load
```text
!TODO
```

### 10.4 HPA Scale-Up (2 -> up to 5)
```text
!TODO
```

### 10.5 HPA Scale-Down (back to 2)
```text
!TODO
```

### 10.6 Fault Tolerance and Updates
```text
!TODO
```

### 10.7 Helm Install, Upgrade, and Uninstall
```text
!TODO
```