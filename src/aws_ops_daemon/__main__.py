"""Module entrypoint for python -m aws_ops_daemon."""

from aws_ops_daemon.cli.main import app


def main() -> None:
    """Execute the CLI application."""
    app()


if __name__ == "__main__":
    main()
