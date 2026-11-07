from unittest.mock import MagicMock

import app.db.session as session_module


def sql_calls(connection):
    return [(str(call.args[0]), call.args[1]) for call in connection.execute.call_args_list]


def test_set_audit_user_tags_the_transaction_in_progress():
    db = MagicMock()
    db.info = {}
    db.in_transaction.return_value = True

    session_module.set_audit_user(db, 42)

    assert db.info[session_module.AUDIT_USER_ID] == 42
    assert sql_calls(db.connection.return_value) == [("SELECT set_config('app.user_id', :user_id, true)", {"user_id": "42"})]


def test_set_audit_user_waits_for_the_next_transaction_when_none_is_open():
    db = MagicMock()
    db.info = {}
    db.in_transaction.return_value = False

    session_module.set_audit_user(db, 42)

    assert db.info[session_module.AUDIT_USER_ID] == 42
    db.connection.assert_not_called()


def test_new_transactions_are_tagged_once_the_user_is_known():
    db = MagicMock()
    db.info = {session_module.AUDIT_USER_ID: 7}
    connection = MagicMock()

    session_module._tag_new_transaction(db, None, connection)

    assert sql_calls(connection) == [("SELECT set_config('app.user_id', :user_id, true)", {"user_id": "7"})]


def test_transactions_without_a_user_are_left_as_the_system():
    db = MagicMock()
    db.info = {}
    connection = MagicMock()

    session_module._tag_new_transaction(db, None, connection)

    connection.execute.assert_not_called()