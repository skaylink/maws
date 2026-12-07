import json
import time
from collections.abc import Callable
from http import HTTPStatus
from typing import Annotated, Any

import typer
from rich.console import Console

from maws.clients.ecs_service_deployment_client.api.services import (
    get_service,
    get_services,
    patch_service,
)
from maws.clients.ecs_service_deployment_client.api.tasks import (
    get_task,
    get_task_run,
    get_tasks,
    patch_task,
    post_task_run,
)
from maws.clients.ecs_service_deployment_client.models import (
    ServiceDeploymentRequest,
    TaskDeploymentRequest,
)
from maws.clients.ecs_service_deployment_client.types import UNSET
from maws.config import CONFIG_FILE_PATH, get_settings

app = typer.Typer(no_args_is_help=True)
services_app = typer.Typer(no_args_is_help=True)
tasks_app = typer.Typer(no_args_is_help=True)
runs_app = typer.Typer(no_args_is_help=True)
app.add_typer(services_app, name="services", help="ECS service commands")
app.add_typer(tasks_app, name="tasks", help="ECS task commands")
tasks_app.add_typer(runs_app, name="runs", help="ECS task run commands")
console = Console()

err_console = Console(stderr=True)

PROFILE_HELP = f"Profile name from {str(CONFIG_FILE_PATH)}"
TIMEOUT_HELP = "Maximum number of seconds to wait before giving up (default: wait indefinitely)"

# shared parameter types for all commands
ProfileOption = Annotated[str | None, typer.Option(help=PROFILE_HELP)]
TimeoutOption = Annotated[int | None, typer.Option(min=1, help=TIMEOUT_HELP, show_default=False)]

# EX_CONFIG from sysexits.h: the invocation is no longer valid
DEPRECATED_EXIT_CODE = 78

# same exit code as GNU coreutils' timeout(1)
TIMEOUT_EXIT_CODE = 124

# ECS lastStatus of a task whose containers have all stopped
TASK_RUN_STOPPED = "STOPPED"


_DEPRECATED_COMMAND_SETTINGS: dict[str, Any] = {
    "hidden": True,
    "context_settings": {"allow_extra_args": True, "ignore_unknown_options": True},
    "add_help_option": False,
}


def _removed_command_hint(command: str, usage: str) -> None:
    """Print a migration hint for a removed top-level command and exit with EX_CONFIG."""
    err_console.print(
        f"'maws ecs {command}' has been removed. Use one of:\n"
        f"  maws ecs services {command} <service-name> {usage}\n"
        f"  maws ecs tasks {command} <task-name> {usage}",
        style="yellow",
    )
    raise typer.Exit(code=DEPRECATED_EXIT_CODE)


@app.command("deploy", **_DEPRECATED_COMMAND_SETTINGS)
def deprecated_deploy(ctx: typer.Context) -> None:
    """
    Removed: use 'ecs services deploy' or 'ecs tasks deploy'
    """
    _removed_command_hint("deploy", "<image> [OPTIONS]")


@app.command("status", **_DEPRECATED_COMMAND_SETTINGS)
def deprecated_status(ctx: typer.Context) -> None:
    """
    Removed: use 'ecs services status' or 'ecs tasks status'
    """
    _removed_command_hint("status", "[OPTIONS]")


# --- shared helpers ---------------------------------------------------------


def _deadline(timeout: int | None) -> float | None:
    """Return the monotonic point in time after which a watcher gives up, or None to wait indefinitely."""
    return None if timeout is None else time.monotonic() + timeout


def _sleep_until_next_check(delay: int, deadline: float | None, timeout: int | None, hint: str) -> None:
    """Sleep before the next poll, or exit with TIMEOUT_EXIT_CODE once the deadline has passed."""
    if deadline is None:
        time.sleep(delay)
        return
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        # soft_wrap: don't insert hard line breaks into the copy-pasteable command in the hint
        console.print(f"\nTimed out after {timeout} seconds. {hint}", style="yellow", soft_wrap=True)
        raise typer.Exit(code=TIMEOUT_EXIT_CODE)
    # never sleep past the deadline, so the last check happens right at the timeout
    time.sleep(min(delay, remaining))


def _error_message(response: Any) -> str | None:
    """Extract the API error message ({"message": ...}) from a response, if any."""
    try:
        return json.loads(response.content).get("message")
    except (TypeError, ValueError, AttributeError):
        return None


def _start_deployment(kind: str, name: str, send: Callable[[], Any]) -> None:
    """Send a deployment request and abort on anything but 201 Created."""
    response = send()
    if response.status_code == HTTPStatus.CREATED:
        console.print(
            f"Deployment successfully started for {kind} [italic]{name}[/italic]",
            style="green",
        )
        return
    content = json.loads(response.content)
    console.print(f"[ERROR] {content.get("message")}", style="red", new_line_start=True)
    raise Exception(f"Deployment failed with status {response.status_code}")


def _wait_for_deployment(
    kind: str,
    name: str,
    delay: int,
    fetch: Callable[[], Any],
    timeout: int | None = None,
) -> None:
    """Poll the deployment status until it succeeds (200), fails, or the timeout is reached."""
    console.print(
        f"Checking deployment status for {kind} [italic]{name}[/italic]",
        end="",
        style="cyan",
    )
    deadline = _deadline(timeout)
    try:
        while True:
            response = fetch()
            match response.status_code:
                case HTTPStatus.ACCEPTED:
                    console.print(".", end="", style="cyan")
                case HTTPStatus.EXPECTATION_FAILED:
                    console.print(
                        f"\nDeployment failed with status {response.status_code}.",
                        style="red",
                    )
                    raise typer.Exit(code=1)
                case HTTPStatus.OK:
                    console.print(
                        f"\nDeployment succeeded with status {response.status_code}.",
                        style="green",
                    )
                    break
                case _:
                    raise Exception(f"\nDeployment failed with status {response.status_code}.")
            _sleep_until_next_check(
                delay,
                deadline,
                timeout,
                f"The deployment continues; check it with 'maws ecs {kind}s status {name}'.",
            )
    except (typer.Exit, typer.Abort):
        raise
    except Exception as e:
        console.print(e, overflow="fold", style="red")
        raise typer.Abort() from e


def _start_task_run(name: str, send: Callable[[], Any]) -> str:
    """Send a run request and return the run ID; abort on anything but 201 Created."""
    response = send()
    if response.status_code == HTTPStatus.CREATED:
        return json.loads(response.content)["task_id"]
    console.print(f"[ERROR] {_error_message(response)}", style="red", new_line_start=True)
    raise Exception(f"Starting task run failed with status {response.status_code}")


def _wait_for_task_run(
    name: str,
    run_id: str,
    delay: int,
    fetch: Callable[[], Any],
    timeout: int | None = None,
) -> None:
    """
    Poll a task run until it has stopped, then exit with the task's exit code.

    Exits 1 if the run stopped without an exit code (e.g. the task never started),
    TIMEOUT_EXIT_CODE on timeout and aborts (1) on API errors.
    """
    console.print(
        f"Checking run [italic]{run_id}[/italic] of task [italic]{name}[/italic]",
        end="",
        style="cyan",
    )
    deadline = _deadline(timeout)
    last_status: str | None = None
    try:
        while True:
            response = fetch()
            if response.status_code != HTTPStatus.OK:
                console.print(f"\n[ERROR] {_error_message(response)}", style="red")
                raise Exception(f"Checking task run failed with status {response.status_code}")
            content = json.loads(response.content)
            status, exit_code = content.get("status"), content.get("exit_code")
            # show each status transition once (PENDING -> RUNNING -> STOPPED), a dot for every other check
            if status != last_status:
                console.print(f" {status}", end="", style="cyan")
                last_status = status
            else:
                console.print(".", end="", style="cyan")
            if status == TASK_RUN_STOPPED:
                if exit_code is None:
                    console.print("\nTask run stopped without an exit code.", style="red")
                    raise typer.Exit(code=1)
                if exit_code == 0:
                    console.print("\nTask run succeeded with exit code 0.", style="green")
                    return
                console.print(f"\nTask run failed with exit code {exit_code}.", style="red")
                # the OS truncates exit codes to 0-255, so never let an odd code turn into a success
                raise typer.Exit(code=exit_code if 0 < exit_code <= 255 else 1)
            _sleep_until_next_check(
                delay,
                deadline,
                timeout,
                f"The task keeps running; check it with 'maws ecs tasks runs status {name} {run_id}'.",
            )
    except (typer.Exit, typer.Abort):
        raise
    except Exception as e:
        console.print(e, overflow="fold", style="red")
        raise typer.Abort() from e


def _list(kind: str, fetch: Callable[[], Any]) -> typer.Abort | None:
    """Print the names returned by a list endpoint."""
    try:
        response = fetch()
        if response.status_code == HTTPStatus.OK:
            names = json.loads(response.content)
            if not names:
                console.print(f"No ECS {kind} available.", style="yellow")
                return None
            for name in names:
                console.print(name)
            return None
        console.print(f"[ERROR] {_error_message(response)}", style="red", new_line_start=True)
        raise Exception(f"Listing {kind} failed with status {response.status_code}")
    except Exception as e:
        console.print(e, overflow="fold", style="red")
        return typer.Abort()


# --- services ---------------------------------------------------------------


@services_app.command("deploy")
def deploy_service(
    service_name: Annotated[str, typer.Argument(help="The name of the service to be updated")],
    image: Annotated[str, typer.Argument(help="The container image to use for the service")],
    force: Annotated[bool, typer.Option(help="Force new deployment, event if images has not changed")] = False,
    secret_arns: Annotated[list[str], typer.Option(help="List of secret ARNs to attach to the service")] = [],
    desired_count: Annotated[
        int | None,
        typer.Option(min=0, help="The desired number of running tasks for the service"),
    ] = None,
    profile: ProfileOption = None,
    timeout: TimeoutOption = None,
) -> None:
    """
    Deploy a new image to an ECS service
    """
    env = get_settings(profile)
    try:
        _start_deployment(
            "service",
            service_name,
            lambda: patch_service.sync_detailed(
                service=service_name,
                client=env.api_client,
                body=ServiceDeploymentRequest(
                    image=image,
                    force=force,
                    secret_arns=secret_arns,
                    # omit the field when not given; the API then keeps the stack's current DesiredCount
                    desired_count=desired_count if desired_count is not None else UNSET,
                ),
            ),
        )
    except Exception as e:
        console.print(e, overflow="fold", style="red")
        raise typer.Abort() from e
    service_status(service_name=service_name, delay=5, profile=profile, timeout=timeout)


@services_app.command("status")
def service_status(
    service_name: Annotated[str, typer.Argument(help="Name of the ECS service to check")],
    delay: Annotated[int, typer.Option(help="The delay to check if the ECS service status")] = 5,
    profile: ProfileOption = None,
    timeout: TimeoutOption = None,
) -> None:
    """
    Get the status of an ECS service deployment
    """
    env = get_settings(profile)
    _wait_for_deployment(
        "service",
        service_name,
        delay,
        lambda: get_service.sync_detailed(service=service_name, client=env.api_client),
        timeout=timeout,
    )


@services_app.command("list")
def list_services(
    profile: ProfileOption = None,
) -> typer.Abort | None:
    """
    List the available ECS services
    """
    env = get_settings(profile)
    return _list("services", lambda: get_services.sync_detailed(client=env.api_client))


# --- tasks ------------------------------------------------------------------


@tasks_app.command("deploy")
def deploy_task(
    task_name: Annotated[str, typer.Argument(help="The name of the scheduled task to be updated")],
    image: Annotated[str, typer.Argument(help="The container image to use for the task")],
    schedule_expression: Annotated[
        str | None,
        typer.Option(help="The schedule expression for the task, e.g. 'cron(0 3 * * ? *)' or 'rate(1 hour)'"),
    ] = None,
    force: Annotated[bool, typer.Option(help="Force new deployment, even if the image has not changed")] = False,
    profile: ProfileOption = None,
    timeout: TimeoutOption = None,
) -> None:
    """
    Deploy a new image to an ECS scheduled task
    """
    env = get_settings(profile)
    try:
        _start_deployment(
            "task",
            task_name,
            lambda: patch_task.sync_detailed(
                task=task_name,
                client=env.api_client,
                body=TaskDeploymentRequest(
                    image=image,
                    force=force,
                    # omit the field entirely when not given; the API falls back to None
                    schedule_expression=schedule_expression if schedule_expression is not None else UNSET,
                ),
            ),
        )
    except Exception as e:
        console.print(e, overflow="fold", style="red")
        raise typer.Abort() from e
    task_status(task_name=task_name, delay=5, profile=profile, timeout=timeout)


@tasks_app.command("status")
def task_status(
    task_name: Annotated[str, typer.Argument(help="Name of the ECS scheduled task to check")],
    delay: Annotated[int, typer.Option(help="The delay to check if the ECS task status")] = 5,
    profile: ProfileOption = None,
    timeout: TimeoutOption = None,
) -> None:
    """
    Get the status of an ECS scheduled task deployment
    """
    env = get_settings(profile)
    _wait_for_deployment(
        "task",
        task_name,
        delay,
        lambda: get_task.sync_detailed(task=task_name, client=env.api_client),
        timeout=timeout,
    )


@tasks_app.command("run")
def run_task(
    task_name: Annotated[
        str,
        typer.Argument(help="Name of the ECS scheduled task to run; falls back to the ECS service of that name"),
    ],
    wait: Annotated[
        bool,
        typer.Option(
            help="Wait for the run to finish and exit with its exit code. With --no-wait only the run ID is printed"
        ),
    ] = True,
    profile: ProfileOption = None,
    timeout: TimeoutOption = None,
) -> None:
    """
    Run an ECS scheduled task or service task once
    """
    env = get_settings(profile)
    try:
        run_id = _start_task_run(
            task_name,
            lambda: post_task_run.sync_detailed(task=task_name, client=env.api_client),
        )
    except Exception as e:
        console.print(e, overflow="fold", style="red")
        raise typer.Abort() from e
    if not wait:
        # plain ID on stdout, so it can be captured: RUN_ID=$(maws ecs tasks run my-task --no-wait)
        console.print(run_id, highlight=False)
        return
    console.print(
        f"Task run [italic]{run_id}[/italic] successfully started for task [italic]{task_name}[/italic]",
        style="green",
    )
    task_run_status(task_name=task_name, run_id=run_id, delay=5, profile=profile, timeout=timeout)


@runs_app.command("status")
def task_run_status(
    task_name: Annotated[str, typer.Argument(help="Name of the ECS task the run was started for")],
    run_id: Annotated[str, typer.Argument(help="ID of the task run, as printed by 'maws ecs tasks run'")],
    delay: Annotated[int, typer.Option(help="Seconds to wait between status checks")] = 5,
    profile: ProfileOption = None,
    timeout: TimeoutOption = None,
) -> None:
    """
    Wait for an ECS task run to finish and exit with its exit code
    """
    env = get_settings(profile)
    _wait_for_task_run(
        task_name,
        run_id,
        delay,
        lambda: get_task_run.sync_detailed(task=task_name, id=run_id, client=env.api_client),
        timeout=timeout,
    )


@tasks_app.command("list")
def list_tasks(
    profile: ProfileOption = None,
) -> typer.Abort | None:
    """
    List the available ECS tasks
    """
    env = get_settings(profile)
    return _list("tasks", lambda: get_tasks.sync_detailed(client=env.api_client))
