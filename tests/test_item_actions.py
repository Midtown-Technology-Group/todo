import pytest

from todo.models import TodoItem
from todo.repository import TodoRepository
from todo.service import TodoService

LISTS = "/me/todo/lists"


class TaskClient:
    def __init__(self):
        self.names = {"a": "Other", "b": "Projects", "c": "Projects"}
        self.tasks = {
            owner: {
                f"{owner}{i}": "completed" if i % 2 else "notStarted" for i in range(4)
            }
            for owner in self.names
        }
        self.reads = []
        self.writes = []

    def get(self, path):
        assert path == LISTS
        self.reads.append(path)
        return {
            "value": [
                {"id": owner, "displayName": name} for owner, name in self.names.items()
            ],
            "@odata.nextLink": "unused-list-page",
        }

    def get_all(self, path):
        self.reads.append(path)
        owner = path.split("/")[-2]
        assert path == f"{LISTS}/{owner}/tasks"
        return {
            "value": [
                {"id": key, "status": status}
                for key, status in self.tasks[owner].items()
            ]
        }

    def patch(self, path, payload):
        assert payload == {"status": "completed"}
        owner, key = self._target(path)
        self.tasks[owner][key] = payload["status"]
        self.writes.append(("patch", path))
        return {"id": key, **payload}

    def delete(self, path):
        owner, key = self._target(path)
        del self.tasks[owner][key]
        self.writes.append(("delete", path))

    def _target(self, path):
        owner, _, key = path.split("/")[-3:]
        assert path == f"{LISTS}/{owner}/tasks/{key}"
        assert key in self.tasks[owner]
        return owner, key


@pytest.mark.parametrize("action", ["complete", "remove"])
def test_bulk_actions_read_only_the_original_selection(action):
    client = TaskClient()
    service = TodoService(TodoRepository(client))
    if action == "complete":
        count = service.complete_items(complete_all=True)
        method, indices = "patch", (0, 2)
    else:
        count = service.remove_items(remove_all=True, completed_only=True)
        method, indices = "delete", (1, 3)

    assert count == 6
    assert client.reads == [LISTS] + [f"{LISTS}/{owner}/tasks" for owner in "abc"]
    assert client.writes == [
        (method, f"{LISTS}/{owner}/tasks/{owner}{i}")
        for owner in "abc"
        for i in indices
    ]


@pytest.mark.parametrize(
    "action, method",
    [(TodoService.complete_items, "patch"), (TodoService.remove_items, "delete")],
)
def test_repeated_ids_keep_selected_lists_and_task_order(action, method):
    client = TaskClient()
    for tasks in client.tasks.values():
        tasks["same"] = "notStarted"
    service = TodoService(TodoRepository(client))
    ids = ["same", "b0", "same", "missing"]
    count = action(service, ids=ids, list_name="Projects")

    assert count == 3
    assert client.writes == [
        (method, f"{LISTS}/b/tasks/b0"),
        (method, f"{LISTS}/b/tasks/same"),
        (method, f"{LISTS}/c/tasks/same"),
    ]
    assert client.reads == [LISTS, f"{LISTS}/b/tasks", f"{LISTS}/c/tasks"]


@pytest.mark.parametrize(
    "action, method",
    [(TodoService.complete_items, "patch"), (TodoService.remove_items, "delete")],
)
def test_no_match_writes_nothing_and_default_uses_first_match(action, method):
    client = TaskClient()
    service = TodoService(TodoRepository(client))
    assert action(service, ids=["missing"]) == 0
    assert action(service, list_name="Projects") == 1
    assert client.writes == [(method, f"{LISTS}/b/tasks/b0")]


class RepeatedRowClient(TaskClient):
    def get_all(self, path):
        page = super().get_all(path)
        if path == f"{LISTS}/a/tasks" and "a0" in self.tasks["a"]:
            rows = page["value"]
            rows.insert(3, {**rows[0], "title": "Updated since the first page"})
        return page


def test_repeated_row_can_be_completed_twice_but_deleted_only_once():
    client = RepeatedRowClient()
    service = TodoService(TodoRepository(client))
    assert service.complete_items(ids=["a0", "a2"]) == 3
    assert client.writes == [
        ("patch", f"{LISTS}/a/tasks/{key}") for key in ("a0", "a2", "a0")
    ]
    client.writes.clear()
    with pytest.raises(ValueError, match="No item found with id 'a0'"):
        service.remove_items(remove_all=True)
    assert client.writes == [
        ("delete", f"{LISTS}/a/tasks/{key}") for key in ("a0", "a1", "a2")
    ]


@pytest.mark.parametrize("list_name", [None, "Other"])
def test_repeated_delete_cannot_take_the_same_id_from_another_list(list_name):
    client = RepeatedRowClient()
    client.tasks["b"]["a0"] = "notStarted"
    service = TodoService(TodoRepository(client))

    with pytest.raises(ValueError, match="No item found with id 'a0'"):
        service.remove_items(ids=["a0"], list_name=list_name)

    assert client.writes == [("delete", f"{LISTS}/a/tasks/a0")]
    assert "a0" in client.tasks["b"]


@pytest.mark.parametrize("error", [RuntimeError, KeyboardInterrupt])
def test_failed_or_cancelled_write_stops_after_prior_success(monkeypatch, error):
    client = TaskClient()
    delete = client.delete

    def fail_second(path):
        if path == f"{LISTS}/a/tasks/a1":
            raise error
        delete(path)

    monkeypatch.setattr(client, "delete", fail_second)
    with pytest.raises(error):
        TodoService(TodoRepository(client)).remove_items(remove_all=True)

    assert client.writes == [("delete", f"{LISTS}/a/tasks/a0")]
    assert "a0" not in client.tasks["a"]
    assert "a1" in client.tasks["a"]


def test_repository_still_resolves_id_only_calls():
    client = TaskClient()
    repo = TodoRepository(client)
    repo.complete_item(item_id="c0")
    repo.remove_item(item_id="b1")

    assert client.writes == [
        ("patch", f"{LISTS}/c/tasks/c0"),
        ("delete", f"{LISTS}/b/tasks/b1"),
    ]
    with pytest.raises(ValueError, match="No item found"):
        repo.remove_item("missing")


@pytest.mark.parametrize("identity", [{"list_id": "a"}, {"id": "a0"}])
def test_incomplete_selection_never_falls_back_to_a_global_lookup(identity):
    client = TaskClient()
    repo = TodoRepository(client)
    item = TodoItem(subject="Incomplete task", **identity)
    for action in (repo.complete_selected_item, repo.remove_selected_item):
        with pytest.raises(ValueError, match="list ID and a task ID"):
            action(item)
    assert client.reads == client.writes == []
