"""缓存更新入口与一键更新脚本的调度测试。"""

import subprocess
import sys

import pytest

from examples.observation import update_caches
from tools import update_all


@pytest.fixture
def recorded_tasks(monkeypatch):
    calls = []
    tasks = {
        name: (lambda name=name: calls.append(name))
        for name in update_caches.DEFAULT_TASKS
    }
    monkeypatch.setattr(update_caches, "TASKS", tasks)
    return calls


def test_no_args_runs_all_five_tasks_in_order(recorded_tasks, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["update_caches.py"])

    assert update_caches.main() == 0
    assert recorded_tasks == [
        "flow", "valuation", "industry", "macro", "value",
    ]


def test_single_task_still_runs_only_requested(recorded_tasks):
    assert update_caches.main(["flow"]) == 0
    assert recorded_tasks == ["flow"]


def test_unknown_task_does_not_run_anything(recorded_tasks):
    assert update_caches.main(["unknown"]) == 2
    assert recorded_tasks == []


def test_update_all_runs_three_steps_in_order(monkeypatch, capsys):
    calls = []

    def fake_run(command, cwd, check):
        calls.append((tuple(command), cwd, check))
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(update_all.subprocess, "run", fake_run)

    assert update_all.main() == 0
    assert [call[0] for call in calls] == [command for _, command in update_all.STEPS]
    assert all(call[1] == update_all.ROOT for call in calls)
    assert all(call[2] is False for call in calls)
    assert all(call[0][0] == sys.executable for call in calls)

    output = capsys.readouterr().out
    assert "update_caches 成功" in output
    assert "generate_data 成功" in output
    assert "export_data 成功" in output
    assert "耗时" in output


def test_update_all_stops_on_failure(monkeypatch, capsys):
    calls = []

    def fake_run(command, cwd, check):
        calls.append(tuple(command))
        return subprocess.CompletedProcess(command, 1 if len(calls) == 2 else 0)

    monkeypatch.setattr(update_all.subprocess, "run", fake_run)

    assert update_all.main() == 1
    assert calls == [command for _, command in update_all.STEPS[:2]]

    output = capsys.readouterr().out
    assert "generate_data 失败" in output
    assert "已停止，后续步骤未执行" in output
    assert "export_data 开始" not in output
