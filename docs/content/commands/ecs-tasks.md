---
title: "maws ecs tasks"
weight: 20
---

Commands for ECS scheduled tasks, i.e. tasks triggered by a schedule (cron/rate) or an event pattern, and for running
ECS tasks once.

| Command                                       | Description                                                     |
| --------------------------------------------- | --------------------------------------------------------------- |
| [`deploy`](#maws-ecs-tasks-deploy)            | Deploy a new image to an ECS scheduled task                     |
| [`status`](#maws-ecs-tasks-status)            | Get the status of an ECS scheduled task deployment              |
| [`run`](#maws-ecs-tasks-run)                  | Run an ECS scheduled task or service task once                  |
| [`runs status`](#maws-ecs-tasks-runs-status)  | Wait for an ECS task run to finish and exit with its exit code  |
| [`runs logs`](#maws-ecs-tasks-runs-logs)      | Print the logs of an ECS task run                               |
| [`list`](#maws-ecs-tasks-list)                | List the available ECS tasks                                    |

## maws ecs tasks deploy

Deploys a new container image to an ECS scheduled task and optionally changes its schedule. After the deployment has
been started, `maws` automatically follows it like [`status`](#maws-ecs-tasks-status) does (polling every 5 seconds)
and only returns once the deployment succeeded, failed, or `--timeout` was reached.

```text
maws ecs tasks deploy [OPTIONS] TASK_NAME IMAGE
```

### Arguments

| Argument    | Description                                     |
| ----------- | ----------------------------------------------- |
| `TASK_NAME` | Name of the scheduled task to update (required) |
| `IMAGE`     | Container image to use for the task (required)  |

### Options

| Option                         | Default      | Description                                                                 |
| ------------------------------ | ------------ | --------------------------------------------------------------------------- |
| `--schedule-expression <expr>` | unchanged    | New schedule, e.g. `cron(0 3 * * ? *)` or `rate(1 hour)`                    |
| `--force / --no-force`         | `--no-force` | Force a new deployment, even if the image has not changed                   |
| `--profile <name>`             | –            | Profile from `~/.skaylink/profile.toml`                                     |
| `--timeout <seconds>`          | –            | Stop waiting after this many seconds and exit with `124`. The deployment continues |

Schedule expressions use the
[EventBridge schedule syntax](https://docs.aws.amazon.com/scheduler/latest/UserGuide/schedule-types.html):
`rate(<value> <unit>)` or `cron(<minutes> <hours> <day-of-month> <month> <day-of-week> <year>)`. Always quote the
expression in the shell.

### Examples

Deploy a new image tag:

```bash
maws ecs tasks deploy nightly-report 123456789012.dkr.ecr.eu-central-1.amazonaws.com/report:2.0.0 --profile dev
```

```text
Deployment successfully started for task nightly-report
Checking deployment status for task nightly-report...
Deployment succeeded with status 200.
```

Deploy and run the task every day at 03:00 UTC:

```bash
maws ecs tasks deploy nightly-report my-registry/report:2.0.0 --schedule-expression 'cron(0 3 * * ? *)'
```

Deploy and run the task every hour:

```bash
maws ecs tasks deploy cleanup my-registry/cleanup:1.4.0 --schedule-expression 'rate(1 hour)'
```

Redeploy the same image:

```bash
maws ecs tasks deploy nightly-report my-registry/report:2.0.0 --force
```

## maws ecs tasks status

Polls the status of the current deployment of an ECS scheduled task and prints a dot for each check until the
deployment is finished. Exits with `0` when the deployment succeeded, `1` when it failed and `124` when `--timeout`
was reached.

```text
maws ecs tasks status [OPTIONS] TASK_NAME
```

### Arguments

| Argument    | Description                                       |
| ----------- | ------------------------------------------------- |
| `TASK_NAME` | Name of the ECS scheduled task to check (required) |

### Options

| Option                | Default | Description                                                                 |
| --------------------- | ------- | --------------------------------------------------------------------------- |
| `--delay <seconds>`   | `5`     | Seconds to wait between status checks                                       |
| `--profile <name>`    | –       | Profile from `~/.skaylink/profile.toml`                                     |
| `--timeout <seconds>` | –       | Stop waiting after this many seconds and exit with `124`. The deployment continues |

### Examples

```bash
maws ecs tasks status nightly-report --profile dev
```

```text
Checking deployment status for task nightly-report..
Deployment succeeded with status 200.
```

```bash
maws ecs tasks status nightly-report --delay 30 --timeout 900
```

## maws ecs tasks run

Starts a single run of an ECS task right away, independently of its schedule, e.g. to run a database migration
before deploying a new release or to trigger a nightly job manually. The run uses the task definition, network
configuration and launch type/capacity provider currently configured for the task.

`TASK_NAME` is resolved in this order:

1. the ECS scheduled task of that name
2. otherwise the ECS service of that name, i.e. a one-off task from the service's current task definition (the
   service itself is not changed)

By default, `maws` then follows the run like [`runs status`](#maws-ecs-tasks-runs-status) does (polling every 5
seconds), prints the **task's logs** and exits with the **exit code of the task** once it has stopped. With
`--no-wait`, `maws` only prints the run ID and returns immediately.

```text
maws ecs tasks run [OPTIONS] TASK_NAME
```

### Arguments

| Argument    | Description                                                      |
| ----------- | ---------------------------------------------------------------- |
| `TASK_NAME` | Name of the scheduled task or service to run (required)          |

### Options

| Option                 | Default  | Description                                                                         |
| ---------------------- | -------- | ----------------------------------------------------------------------------------- |
| `--wait / --no-wait`   | `--wait` | Wait for the run to finish. With `--no-wait` only the run ID is printed to stdout   |
| `--logs / --no-logs`   | `--logs` | Print the task's logs while waiting, see [Logs](#logs)                              |
| `--container <name>`   | –        | Container to show the logs of. Default: the first essential container with `awslogs` |
| `--profile <name>`     | –        | Profile from `~/.skaylink/profile.toml`                                             |
| `--timeout <seconds>`  | –        | Stop waiting after this many seconds and exit with `124`. The task keeps running    |

### Exit codes

| Code    | Meaning                                                                                       |
| ------- | --------------------------------------------------------------------------------------------- |
| `0`     | The task ran and all containers exited with `0` (with `--no-wait`: the run was started)       |
| `1-255` | The first non-zero exit code of the task's containers                                         |
| `1`     | The run could not be started, the task failed to start (e.g. wrong image, image pull error, missing secret), or an API error occurred |
| `124`   | `--timeout` was reached                                                                       |

When the task failed, `maws` also prints the ECS stop code and reason, e.g.
`Task run failed (TaskFailedToStart: CannotStartContainerError: ...)`.

### Logs

While waiting, `maws` prints the CloudWatch logs of one container as they arrive. After the task has stopped, it
waits up to 6 seconds for the last lines, because CloudWatch receives them with a short delay.

- Log lines go to **stdout**, everything else (status, result, warnings) to **stderr**. So
  `maws ecs tasks run db-migrate > migrate.log` writes only the task's output to the file.
- Logs are only available for containers using the `awslogs` log driver. If the logs can't be read, `maws` prints a
  `[WARN] Logs are not available: ...` once and keeps waiting for the exit code; the result is not affected.
- Use `--no-logs` to only wait for the exit code. The status is then shown as a single progress line.

> [!WARNING]
> Task logs may contain sensitive data. They end up wherever the output of `maws` goes, e.g. in CI job logs.

### Examples

Run a migration and wait for it:

```bash
maws ecs tasks run db-migrate --profile dev
```

```text
Task run 8f3c1a2b4d5e6f708192a3b4c5d6e7f8 successfully started for task db-migrate
Checking run 8f3c1a2b4d5e6f708192a3b4c5d6e7f8 of task db-migrate
Status: PENDING
Status: RUNNING
Running migrations ...
Migrated 3 tables.
Status: STOPPED
Task run succeeded with exit code 0.
```

Failing task:

```text
Task run 8f3c1a2b4d5e6f708192a3b4c5d6e7f8 successfully started for task db-migrate
Checking run 8f3c1a2b4d5e6f708192a3b4c5d6e7f8 of task db-migrate
Status: PENDING
Status: RUNNING
Running migrations ...
SQLSTATE[42S01]: Base table or view already exists
Status: STOPPED
Task run failed with exit code 3 (EssentialContainerExited: Essential container in task exited).
```

Without logs:

```bash
maws ecs tasks run db-migrate --no-logs
```

```text
Task run 8f3c1a2b4d5e6f708192a3b4c5d6e7f8 successfully started for task db-migrate
Checking run 8f3c1a2b4d5e6f708192a3b4c5d6e7f8 of task db-migrate PENDING... RUNNING........ STOPPED
Task run succeeded with exit code 0.
```

Run a one-off task from a service's task definition:

```bash
maws ecs tasks run my-service
```

Start the run in the background and check on it later:

```bash
RUN_ID=$(maws ecs tasks run nightly-report --no-wait)
# ...
maws ecs tasks runs status nightly-report "$RUN_ID"
```

## maws ecs tasks runs status

Polls the status of a task run started with [`run`](#maws-ecs-tasks-run) and prints its logs until the task has
stopped, then exits with the task's exit code. Output, logs and exit codes are the same as for
[`run`](#maws-ecs-tasks-run) (see [Exit codes](#exit-codes) and [Logs](#logs)). The logs are printed from the
beginning, so this also works for a run started with `--no-wait`.

```text
maws ecs tasks runs status [OPTIONS] TASK_NAME RUN_ID
```

### Arguments

| Argument    | Description                                                     |
| ----------- | --------------------------------------------------------------- |
| `TASK_NAME` | Name of the task or service the run was started for (required)  |
| `RUN_ID`    | ID of the run, as printed by `maws ecs tasks run` (required)    |

### Options

| Option                | Default  | Description                                                                 |
| --------------------- | -------- | --------------------------------------------------------------------------- |
| `--delay <seconds>`   | `5`      | Seconds to wait between status checks                                       |
| `--logs / --no-logs`  | `--logs` | Print the task's logs while waiting                                         |
| `--container <name>`  | –        | Container to show the logs of. Default: the first essential container with `awslogs` |
| `--profile <name>`    | –        | Profile from `~/.skaylink/profile.toml`                                     |
| `--timeout <seconds>` | –        | Stop waiting after this many seconds and exit with `124`. The task keeps running |

### Examples

```bash
maws ecs tasks runs status nightly-report 8f3c1a2b4d5e6f708192a3b4c5d6e7f8 --timeout 3600
```

```text
Checking run 8f3c1a2b4d5e6f708192a3b4c5d6e7f8 of task nightly-report
Status: RUNNING
Generating report for 2026-12-06 ...
Status: STOPPED
Task run succeeded with exit code 0.
```

> [!NOTE]
> ECS only keeps stopped tasks for a limited time (usually about an hour). After that, or if the run belongs to a
> different task, `maws` prints `[ERROR] Task Run Not Found` and exits with `1`. The logs stay available longer,
> see [`runs logs`](#maws-ecs-tasks-runs-logs).

## maws ecs tasks runs logs

Prints the logs of a task run that are available right now, without waiting, and exits. Like with `run`, the log
lines go to stdout.

```text
maws ecs tasks runs logs [OPTIONS] TASK_NAME RUN_ID
```

### Arguments

| Argument    | Description                                                     |
| ----------- | --------------------------------------------------------------- |
| `TASK_NAME` | Name of the task or service the run was started for (required)  |
| `RUN_ID`    | ID of the run, as printed by `maws ecs tasks run` (required)    |

### Options

| Option               | Default | Description                                                                 |
| -------------------- | ------- | --------------------------------------------------------------------------- |
| `--container <name>` | –       | Container to show the logs of. Default: the first essential container with `awslogs` |
| `--profile <name>`   | –       | Profile from `~/.skaylink/profile.toml`                                     |

Exits with `0` when the logs could be read, also if there are none (yet), and with `1` otherwise, e.g. for an unknown
run or a container without the `awslogs` log driver.

### Examples

```bash
maws ecs tasks runs logs db-migrate 8f3c1a2b4d5e6f708192a3b4c5d6e7f8 > migrate.log
```

Logs of a sidecar container:

```bash
maws ecs tasks runs logs db-migrate 8f3c1a2b4d5e6f708192a3b4c5d6e7f8 --container log-router
```

## maws ecs tasks list

Prints the names of all ECS scheduled tasks you can deploy to, one per line.

```text
maws ecs tasks list [OPTIONS]
```

### Options

| Option             | Default | Description                             |
| ------------------ | ------- | --------------------------------------- |
| `--profile <name>` | –       | Profile from `~/.skaylink/profile.toml` |

### Examples

```bash
maws ecs tasks list --profile dev
```

```text
task-a
task-b
```

If no tasks are available, `maws` prints `No ECS tasks available.`
