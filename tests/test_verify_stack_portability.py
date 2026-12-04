from pathlib import Path

from ops.mlops import verify_stack


def test_native_compose_uses_checkout_and_preserves_explicit_path(monkeypatch):
    monkeypatch.setattr(verify_stack.sys, "platform", "darwin")
    command = verify_stack.compose_command()
    assert command[:3] == ["docker", "compose", "-f"]
    assert Path(command[3]).is_file()
    assert Path(command[3]).name == "docker-compose.yml"
    assert verify_stack.compose_command("/tmp/project with spaces/compose.yaml")[-1] == "/tmp/project with spaces/compose.yaml"


def test_windows_preserves_wsl_bench_command(monkeypatch):
    monkeypatch.setattr(verify_stack.sys, "platform", "win32")
    command = verify_stack.compose_command("/mnt/c/clone/ops/mlops/compose.yaml")
    assert command == ["wsl", "-d", "Ubuntu", "--", "docker", "compose", "-f",
                       "/mnt/c/clone/ops/mlops/compose.yaml"]
    assert verify_stack.compose_command()[-1] == "/mnt/y/src/ChickenLittle/ops/mlops/compose.yaml"


def test_auto_mode_prefers_docker_desktop_on_windows(monkeypatch):
    import shutil
    monkeypatch.setattr(verify_stack.sys, "platform", "win32")
    monkeypatch.setattr(shutil, "which", lambda name: "C:/docker/docker.exe" if name == "docker" else None)
    command = verify_stack.select_compose_command()
    assert command[:3] == ["docker", "compose", "-f"] and Path(command[3]).name == "docker-compose.yml"
    # Um caminho do WSL ou o modo explícito mantêm a bancada WSL.
    assert verify_stack.select_compose_command("/mnt/c/clone/compose.yaml")[0] == "wsl"
    assert verify_stack.select_compose_command(mode="wsl")[0] == "wsl"
    # Sem o comando docker no Windows, auto volta para a bancada WSL.
    monkeypatch.setattr(shutil, "which", lambda name: None)
    assert verify_stack.select_compose_command()[0] == "wsl"
    assert verify_stack.select_compose_command(mode="native")[0] == "docker"
