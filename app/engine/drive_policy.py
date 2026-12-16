"""Narrow owner-approved practice action; shared by adapter and worker."""
REQUEST = "type Skydive practice in TextEdit"
TEXT = "Skydive practice"
PLAN = f'type "{TEXT}"\ndone "Practice complete"\n'
BUNDLE = "com.apple.TextEdit"
REQUIRED = frozenset(("Screen Recording", "Accessibility", "Input Monitoring", "Post events"))


def missing_permissions(rows):
    checks = {name: status for name, status, _ in rows}
    return sorted(name for name in REQUIRED if checks.get(name) != "ok")


def allowed(command):
    if command.verb == "type":
        return command.args.get("text") == TEXT
    return command.verb == "done"
