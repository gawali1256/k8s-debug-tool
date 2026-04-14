#!/usr/bin/env python3
import argparse
import textwrap
from typing import Iterable, List, Optional, Tuple

from kubernetes import client, config
from kubernetes.client import V1ContainerStatus, V1Pod
from kubernetes.client.rest import ApiException

# Container never ran — kube-apiserver returns 400 if we ask for logs.
_WAITING_NO_LOGS = frozenset(
    {
        "ImagePullBackOff",
        "ErrImagePull",
        "InvalidImageName",
        "CreateContainerConfigError",
    }
)


def load_kubeconfig():
    try:
        config.load_incluster_config()
    except config.ConfigException:
        config.load_kube_config()


def _fmt_ts(ts) -> str:
    if ts is None:
        return ""
    s = str(ts)
    return s.replace("T", " ").replace("+00:00", " UTC") if "T" in s else s


def collect_exact_issues(pod) -> List[str]:
    """Human-readable lines describing what is wrong with this pod."""
    lines: List[str] = []
    phase = pod.status.phase
    if phase in ("Failed", "Unknown"):
        lines.append(f"Pod phase: {phase}")
    if pod.status.reason:
        lines.append(f"Pod reason: {pod.status.reason}")
    if pod.status.message:
        lines.append(f"Pod message: {pod.status.message}")

    for label, statuses in (
        ("container", pod.status.container_statuses),
        ("init", pod.status.init_container_statuses),
    ):
        if not statuses:
            continue
        for cs in statuses:
            name = f"{label} '{cs.name}'"
            if cs.state and cs.state.waiting:
                w = cs.state.waiting
                parts = [p for p in (w.reason, w.message) if p]
                if parts:
                    lines.append(f"{name} waiting: {' — '.join(parts)}")
            if cs.state and cs.state.terminated:
                t = cs.state.terminated
                exit_part = (
                    f"exit {t.exit_code}" if t.exit_code is not None else "exited"
                )
                reason = t.reason or ""
                msg = (t.message or "").strip()
                if reason or msg or (t.exit_code not in (None, 0)):
                    detail = " — ".join(
                        p for p in (reason, msg[:500] if msg else "") if p
                    )
                    lines.append(f"{name} terminated ({exit_part}){': ' + detail if detail else ''}")

    if not lines and phase == "Pending":
        lines.append(
            "Pod is Pending (scheduling, image pull, or volumes — see Events below)"
        )
    return lines


def pod_has_actionable_issues(pod) -> bool:
    if pod.status.phase in ("Failed", "Unknown"):
        return True
    for cs in pod.status.container_statuses or []:
        if cs.state and cs.state.waiting and (cs.state.waiting.reason or cs.state.waiting.message):
            return True
        if cs.state and cs.state.terminated:
            t = cs.state.terminated
            if t and (t.exit_code not in (None, 0) or t.reason or t.message):
                return True
    for ics in pod.status.init_container_statuses or []:
        if ics.state and ics.state.waiting and (
            ics.state.waiting.reason or ics.state.waiting.message
        ):
            return True
        if ics.state and ics.state.terminated:
            t = ics.state.terminated
            if t and (t.exit_code not in (None, 0) or t.reason or t.message):
                return True
    return False


def print_describe_block(pod) -> None:
    """kubectl describe-like summary from the Pod object."""
    meta = pod.metadata
    status = pod.status
    print("  --- Describe (summary) ---")
    print(f"  Name:         {meta.name}")
    print(f"  Namespace:    {meta.namespace}")
    if status.start_time:
        print(f"  Started:      {_fmt_ts(status.start_time)}")
    print(f"  Phase:        {status.phase}")
    if status.host_ip:
        print(f"  Host IP:      {status.host_ip}")
    if status.pod_ip:
        print(f"  Pod IP:       {status.pod_ip}")
    if spec_node := (pod.spec.node_name if pod.spec else None):
        print(f"  Node:         {spec_node}")
    elif status.reason:
        print(f"  Reason:       {status.reason}")

    conds = status.conditions or []
    if conds:
        print("  Conditions:")
        for c in conds:
            msg = f" — {c.message}" if c.message else ""
            print(
                f"    {c.type}: {c.status}"
                f"{(' reason=' + c.reason) if c.reason else ''}{msg}"
            )

    def print_cs_list(title: str, statuses: Optional[Iterable]) -> None:
        if not statuses:
            return
        print(f"  {title}:")
        for cs in statuses:
            ready = getattr(cs, "ready", None)
            restarts = getattr(cs, "restart_count", 0)
            line = f"    {cs.name}: ready={ready} restarts={restarts}"
            print(line)
            if cs.state:
                if cs.state.waiting:
                    w = cs.state.waiting
                    if w.reason or w.message:
                        print(
                            f"      waiting: "
                            f"{' — '.join(p for p in (w.reason, w.message) if p)}"
                        )
                if cs.state.terminated:
                    t = cs.state.terminated
                    tail = " — ".join(
                        p
                        for p in (
                            f"exit {t.exit_code}" if t.exit_code is not None else "",
                            t.reason,
                            (t.message or "")[:300],
                        )
                        if p
                    )
                    if tail:
                        print(f"      terminated: {tail}")

    print_cs_list("Containers", status.container_statuses)
    print_cs_list("Init containers", status.init_container_statuses)


def print_events(v1: client.CoreV1Api, namespace: str, pod: V1Pod) -> None:
    pod_name = pod.metadata.name
    uid = pod.metadata.uid
    selectors = [
        f"involvedObject.kind=Pod,involvedObject.name={pod_name},involvedObject.uid={uid}",
        f"involvedObject.kind=Pod,involvedObject.name={pod_name}",
    ]
    evs = None
    last_err: Optional[ApiException] = None
    for fs in selectors:
        try:
            evs = v1.list_namespaced_event(namespace, field_selector=fs)
            break
        except ApiException as e:
            last_err = e
    if evs is None:
        print(f"  (Could not list events: {last_err.status if last_err else '?'} {last_err.reason if last_err else ''})")
        return

    def _event_sort_key(e):
        t = e.last_timestamp or e.event_time or e.first_timestamp
        return t.isoformat() if getattr(t, "isoformat", None) else str(t or "")

    items = sorted((e for e in evs.items if e), key=_event_sort_key)
    print("  --- Recent events ---")
    if not items:
        print("  (no events returned)")
        return
    for e in items[-15:]:
        t = _fmt_ts(e.last_timestamp or e.event_time or e.first_timestamp)
        src = getattr(e.source, "component", "") or ""
        typ = e.type or ""
        msg = (e.message or "").replace("\n", " ")
        print(f"  [{t}] {typ} {src} {e.reason or ''}: {msg}".strip())


def _container_status_by_name(
    pod: V1Pod, cname: str
) -> Optional[V1ContainerStatus]:
    for cs in pod.status.container_statuses or []:
        if cs.name == cname:
            return cs
    return None


def _explain_skip_logs(cs: Optional[V1ContainerStatus]) -> Optional[str]:
    """If set, do not call the log API; print this line instead."""
    if cs is None or not cs.state:
        return None
    if cs.state.waiting:
        r = (cs.state.waiting.reason or "").strip()
        if r in _WAITING_NO_LOGS:
            return (
                f"No logs: container never started ({r}). "
                "Use Events and Describe above; there is nothing on stdout/stderr yet."
            )
        if r in ("PodInitializing",):
            return f"No logs yet ({r})."
    return None


def _read_log(
    v1: client.CoreV1Api,
    namespace: str,
    pod_name: str,
    cname: str,
    tail: int,
    timestamps: bool,
    previous: bool,
) -> str:
    return v1.read_namespaced_pod_log(
        pod_name,
        namespace,
        container=cname,
        tail_lines=tail,
        timestamps=timestamps,
        previous=previous,
    )


def _friendly_log_error(e: ApiException) -> str:
    if e.status == 400:
        return (
            "No logs: API rejected the request (container not running / no log stream). "
            "Common when the image has not been pulled yet or the container never started."
        )
    body = (getattr(e, "body", None) or "")[:200]
    tail = f" {body}" if body else ""
    return f"No logs: {e.status} {e.reason or ''}{tail}"


def print_container_logs(
    v1: client.CoreV1Api,
    namespace: str,
    pod: V1Pod,
    container_names: List[str],
    tail: int,
    timestamps: bool,
) -> None:
    pod_name = pod.metadata.name
    print("  --- Logs (tail) ---")
    for cname in container_names:
        cs = _container_status_by_name(pod, cname)
        skip = _explain_skip_logs(cs)
        if skip:
            print(f"  [{cname}] {skip}")
            continue

        attempts: List[bool] = [False]
        if cs and cs.state and cs.state.waiting:
            wr = (cs.state.waiting.reason or "").strip()
            if wr == "CrashLoopBackOff":
                attempts = [True, False]
        elif cs and (cs.restart_count or 0) > 0:
            attempts = [False, True]

        log: Optional[str] = None
        last_err: Optional[ApiException] = None
        for use_prev in attempts:
            try:
                candidate = _read_log(
                    v1, namespace, pod_name, cname, tail, timestamps, use_prev
                )
                last_err = None
                if (candidate or "").strip():
                    log = candidate
                    break
                log = candidate
            except ApiException as e:
                last_err = e

        if last_err is not None and not ((log or "").strip()):
            print(f"  [{cname}] {_friendly_log_error(last_err)}")
            continue

        text = (log or "").rstrip()
        print(f"  --- [{cname}] ---")
        if not text:
            print(
                "  (no stdout/stderr in this tail — the process may have exited "
                "without printing anything; check Events if the container failed)"
            )
        else:
            for line in text.splitlines():
                print(textwrap.indent(line, "  "))


def container_names_for_logs(pod) -> List[str]:
    """Containers to try for logs (running or recently failed)."""
    names: List[str] = []
    spec = pod.spec
    if not spec:
        return names
    for c in spec.containers or []:
        names.append(c.name)
    return names


def run_report(
    namespace: str,
    tail: int,
    show_logs: bool,
    show_events: bool,
    show_describe: bool,
    log_timestamps: bool,
    only_failing: bool,
) -> None:
    v1 = client.CoreV1Api()
    pods = v1.list_namespaced_pod(namespace=namespace)

    print(f"=== Pods in namespace: {namespace} ===")
    for pod in pods.items:
        print(f"{pod.metadata.name}  {pod.status.phase}")

    print(f"\n=== Pods with issues in {namespace} ===")
    problem_pods: List[Tuple[V1Pod, List[str]]] = []
    for pod in pods.items:
        issues = collect_exact_issues(pod)
        actionable = pod_has_actionable_issues(pod)
        if only_failing and not issues and not actionable:
            continue
        if issues or actionable or pod.status.phase in ("Failed", "Unknown"):
            problem_pods.append((pod, issues))

    if not problem_pods:
        print("(none detected)")
        return

    for pod, issues in problem_pods:
        name = pod.metadata.name
        print()
        print(f"{'=' * 60}")
        print(f"Pod: {name}")
        print(f"{'=' * 60}")
        print("  Exact issue(s):")
        for line in issues:
            print(textwrap.indent(line, "    • "))
        if not issues:
            print("    (see describe/events below)")

        if show_describe:
            print_describe_block(pod)
        if show_events:
            print_events(v1, namespace, pod)
        if show_logs:
            names = container_names_for_logs(pod)
            if names:
                print_container_logs(
                    v1, namespace, pod, names, tail, log_timestamps
                )
            else:
                print("  --- Logs ---")
                print("  (no containers in spec)")


def main():
    parser = argparse.ArgumentParser(
        description="K8s debug tool — list pods, describe problems, events, and logs"
    )
    parser.add_argument(
        "--namespace", "-n", default="default", help="Namespace to scan"
    )
    parser.add_argument(
        "--only-failing",
        action="store_true",
        help="Only print detailed sections for pods that look unhealthy",
    )
    parser.add_argument(
        "--tail",
        type=int,
        default=80,
        metavar="N",
        help="Log lines per container (default: 80)",
    )
    parser.add_argument("--no-logs", action="store_true", help="Skip container logs")
    parser.add_argument("--no-events", action="store_true", help="Skip events")
    parser.add_argument(
        "--no-describe", action="store_true", help="Skip describe-style summary"
    )
    parser.add_argument(
        "--no-log-timestamps",
        action="store_true",
        help="Omit timestamps in log lines",
    )

    args = parser.parse_args()

    load_kubeconfig()
    run_report(
        namespace=args.namespace,
        tail=args.tail,
        show_logs=not args.no_logs,
        show_events=not args.no_events,
        show_describe=not args.no_describe,
        log_timestamps=not args.no_log_timestamps,
        only_failing=args.only_failing,
    )


if __name__ == "__main__":
    main()
