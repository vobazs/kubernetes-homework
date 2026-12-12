# Kubernetes Homework - Two-Tier Web Application

## 1. Application Overview

This project is a two-tier web application running on Kubernetes in the `bxtq84` namespace.

The repsoitory to the project: https://github.com/vobazs/kubernetes-homework.git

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
![k8s applied](screenshots/k8s_applied.png)

In case the node has external IP, it can be reached outside the cluster:
```bash
curl http://<KUBERNETES-NODE-IP>:31459/
curl http://<KUBERNETES-NODE-IP>:31459/api/message
curl http://<KUBERNETES-NODE-IP>:31459/api/info
curl http://<KUBERNETES-NODE-IP>:31459/api/compute?seconds=3
```


### Test Results

**Nginx Frontend and Backend Communication:**
![Nginx Frontend](screenshots/nginx_frontend.png)
````text
In my case there was no external IP address, so i used port forwarding vis ssh so I could open the webpage on loaclhost.
````
**Different Backend Hostnames (`/api/info`) and Replicas:**
![Different Backend](screenshots/api_info_repeated_call.png)
```text
We can clearly see that repeated calls use different pods, not always the same pod is used.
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
kubectl apply -f k8s/load-generator-configmap.yaml
kubectl rollout restart deployment/python-load-generator -n bxtq84
```

Experiments:
* **Low load:** `REQUEST_INTERVAL=5`, `COMPUTE_DURATION=1`, `CONCURRENT_REQUESTS=1`
* **Medium load:** `REQUEST_INTERVAL=1`, `COMPUTE_DURATION=5`, `CONCURRENT_REQUESTS=3`
* **High load:** `REQUEST_INTERVAL=1`, `COMPUTE_DURATION=10`, `CONCURRENT_REQUESTS=10`

The results of these ar experiments are presented in the next paragraph.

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

### Test Results

**CPU Consumption Under Load (Low, Medium, High):**
**Low load:** `REQUEST_INTERVAL=5`, `COMPUTE_DURATION=1`, `CONCURRENT_REQUESTS=1`:
![CPU low load](screenshots/low_load.png)
**Medium load:** `REQUEST_INTERVAL=1`, `COMPUTE_DURATION=5`, `CONCURRENT_REQUESTS=3`:
![CPU medium load](screenshots/medium_load.png)
**High load:** `REQUEST_INTERVAL=1`, `COMPUTE_DURATION=10`, `CONCURRENT_REQUESTS=10`:
![CPU high load](screenshots/high_load.png)

## 7. Horizontal Pod Autoscaling (HPA)

`python-hpa` (`autoscaling/v2`) scales `python-backend` between **2** and **5** replicas with a target of **50%** average CPU utilization.

**How CPU requests, utilization, and HPA work together:**
Each backend Pod requests `100m` CPU, so 50% target means `50m` average CPU per Pod. When high load pushes CPU usage above 50%, HPA adds more Pods (up to 5) to share the load. When the load drops below 50%, HPA waits a few minutes to be sure the load stays low, then scales back down to 2 replicas.

### Test Results

**HPA Scale-Up (2 -> up to 5):**
![CPU low load hpa](screenshots/low_load_hpa.png)
```text
The config file was at first at a higher load so i had to downgrade it first, but unfortunately base don the average cpu loads it wouldn't go back to 2 replicas only 3.
```
![CPU medium load hpa](screenshots/medium_load_hpa.png)
```text
This image shows that the medium load already pushd up the numbers to 5.
```
![CPU high load hpa desc](screenshots/high_load_hpa_desc.png)
```text
This image was taken after the high load, and it describes the hpa in my namespace, as we can see first I gowgraded then up and up again.
```

**HPA Scale-Down (back to 2):**
![hpa scale down](screenshots/hpa_scale_down.png)
```text
We manually set the replica count back to 0 so is went back to the desired number of 2 replicas. After this I changed back the load to low.
```

## 8. Fault Tolerance and Updates

Deleting a `python-backend` Pod or the `nginx-frontend` Pod manually causes Kubernetes to automatically create a replacement Pod. The backend stays available during deletion because of the second replica.

* **Deployment:** Manages the application state, replica count, and updates by controlling ReplicaSets.
* **ReplicaSet:** Makes sure the required number of Pod copies are always running.
* **Service:** Gives a fixed internal DNS name and IP address and sends traffic to healthy Pods.
* **Why deleting a Pod does not break the app:** The ReplicaSet notices a Pod is missing and immediately starts a new one. The Service only sends traffic to ready Pods.
* **Effect on HPA when a Python Pod is deleted:** The HPA target replica count stays the same. The ReplicaSet simply recreates the deleted Pod to keep the current target count.

### Test Results

**Pod Recovery (Python & Nginx), Nginx ConfigMap Update, and Python v2.0 Rolling Update:**
![pod recovery](screenshots/pod_recovery.png)
```text
Unfortunately i wasn't fast enoguh to capture the creation of the new pod, but we can see that the age is low enough.
```
![nginx rollout](screenshots/nginx_rollout.png)
![nginx frontend v2](screenshots/nginx_frontend_2.png)
```text
I changed teh prarapgaph in the index.html and after the roullout it was live on the page.
```
![image v2](screenshots/image_v2.png)
```text
It easily changed to the v2 of the image I created earlier.
```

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
helm get values webapp -n bxtq84 --all
```

Uninstall:
```bash
helm uninstall webapp -n bxtq84
```

**What happens on uninstall:** `helm uninstall` removes all resources created by the chart (Deployments, Services, ConfigMaps, HPA). The `bxtq84` namespace is **not** deleted, so the app can be installed again anytime with `./deploy.sh`.

### Test Results

**Helm Install, Upgrade, and Uninstall:**
![helm installation prep](screenshots/helm_prep.png)
```text
First of all I removed the raw kubernetes manifest.
```
![helm installation](screenshots/helm_installation.png)
```text
The installation gave back everyting as it should be.
```
![helm upgrade](screenshots/helm_upgrade.png)
```text
I chenged the requestInterval count to 2 and upgraded it with helm.
```
![helm uninstall](screenshots/helm_uninstall.png)
```text
The uninstall deleted all resources as inteded and left the namespace so then it could be reisntalled.
```
![helm reinstall](screenshots/helm_reinstall.png)
```text
After the uninstall I reinstalled it, but forget to set the load back so that the cluster wont be overloaded so I upgraded the file.
```