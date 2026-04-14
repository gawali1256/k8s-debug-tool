🚀 k8s-debug-tool

A lightweight CLI helper for DevOps engineers to quickly inspect Kubernetes pods and highlight common failure states.

Designed to speed up debugging by surfacing issues like CrashLoopBackOff, failed pods, and termination errors without digging through verbose kubectl output.


# k8s-debug-tool

CLI helper for DevOps: list pods in a Kubernetes namespace and highlight common problem states (failed phase, CrashLoopBackOff, terminated with messages).

Requires a valid kubeconfig (or in-cluster credentials when run inside a pod).

## Install

```bash
pip install k8s-debug-tool
```

## Usage

```bash
k8s-debug --namespace default
k8s-debug -n kube-system
```

## Build and publish (maintainers)

From this directory (`k8s-debug-tool/`):

```bash
python -m pip install --upgrade build twine
python -m build
python -m twine upload dist/*
```

Use an [API token](https://pypi.org/help/#apitoken) as the password when `twine` prompts you.

Before the first upload, create the project on [PyPI](https://pypi.org/) (or use `twine` with a token that has upload scope). If the name `k8s-debug-tool` is taken, change `name` in `pyproject.toml` and pick a unique name on PyPI.

## License

MIT — see `LICENSE`.

🔍 Features
Detect pods in CrashLoopBackOff
Identify Failed pod phases
Highlight terminated containers with error messages
Namespace-scoped debugging
Simple, fast CLI output for quick troubleshooting
⚙️ Requirements
Access to a Kubernetes cluster
Valid kubeconfig file
(or in-cluster credentials when running inside a pod)
📦 Installation
pip install k8s-debug-tool
⚡ Usage
k8s-debug --namespace default

or shorthand:

k8s-debug -n kube-system
🧠 What It Helps With

Instead of manually checking:

kubectl get pods
kubectl describe pod <pod-name>
kubectl logs <pod>

You can quickly see problematic pods and their states in one place.

🖥 Example Output

(Add a screenshot or terminal output here for better visibility)

NAMESPACE     POD NAME         STATUS               ISSUE
default       api-server       CrashLoopBackOff     restarting repeatedly
kube-system   metrics-server   Failed               container exited
🛠 Development & Publishing

From the project root (k8s-debug-tool/):

1. Install build tools
python -m pip install --upgrade build twine
2. Build package
python -m build
3. Upload to PyPI
python -m twine upload dist/*
Use your PyPI API token as the password when prompted.
📌 Notes
Make sure the package name is available on PyPI
If k8s-debug-tool is already taken, update the name in pyproject.toml
🤝 Contributing

Contributions, bug reports, and feature requests are welcome!

Feel free to:

Open issues
Submit pull requests
Suggest improvements
📜 License


