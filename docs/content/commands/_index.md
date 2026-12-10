---
title: "Commands"
weight: 30
---

All commands follow the pattern `maws <group> <resource> <action> [ARGUMENTS] [OPTIONS]`. Running a command group
without a subcommand prints its help, and every command accepts `--help`.

```bash
maws --help
maws ecs --help
maws ecs services deploy --help
```

## maws

The root command.

| Option                 | Description                                         |
| ---------------------- | --------------------------------------------------- |
| `--install-completion` | Install shell completion for the current shell      |
| `--show-completion`    | Print the completion script for the current shell   |
| `--help`               | Show the help and exit                              |

## maws ecs

ECS management commands. Contains two resource groups:

- [`maws ecs services`](ecs-services.md) – long-running ECS services
- [`maws ecs tasks`](ecs-tasks.md) – ECS scheduled tasks (triggered by a schedule or an event pattern) and one-off
  task runs

## Common options

| Option              | Description                                                                       |
| ------------------- | --------------------------------------------------------------------------------- |
| `--profile <name>`  | Profile from `~/.skaylink/profile.toml`. Without it, environment variables are used. See [Configuration](../configuration.md). |
| `--timeout <seconds>` | Accepted by every command that waits for something (`deploy`, `status`, `run`, `runs status`). Maximum number of seconds to wait (`>= 1`). Without it, `maws` waits indefinitely. On timeout `maws` exits with `124`; the deployment or task run itself is **not** cancelled and keeps going. |

## Exit codes

| Code    | Meaning                                                                                      |
| ------- | -------------------------------------------------------------------------------------------- |
| `0`     | Success                                                                                      |
| `1`     | Deployment or task run could not be started, deployment failed, task run failed to start, or configuration/authentication error |
| `2`     | Invalid usage, e.g. missing argument or invalid option value                                 |
| `78`    | A [deprecated command](deprecations.md) was called                                           |
| `124`   | `--timeout` was reached before the deployment or task run finished                           |
| `1-255` | [`maws ecs tasks run`](ecs-tasks.md#maws-ecs-tasks-run) and [`runs status`](ecs-tasks.md#maws-ecs-tasks-runs-status): the exit code of the task's containers |

> [!NOTE]
> The task run commands pass the container's exit code through, so a task that itself exits with `1`, `2`, `78` or
> `124` can't be told apart from the `maws` exit codes above by the exit code alone. The output tells them apart.
