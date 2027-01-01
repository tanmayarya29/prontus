"""Linux accessibility (AT-SPI) spoken straight over D-Bus, so that no system Python packages are needed.

The connection is given in, which lets the tests answer in place of a desktop.
"""

from __future__ import annotations

import threading

REGISTRY = ("org.a11y.atspi.Registry", "/org/a11y/atspi/accessible/root")
NULL_PATH = "/org/a11y/atspi/null"
TIMEOUT = 0.6
# Numbers from at-spi2-core's AtspiStateType.
ACTIVE, CHECKED, EDITABLE, ENABLED, FOCUSED, MODAL, SELECTED, SENSITIVE, SHOWING, VISIBLE, IS_DEFAULT = (
    1,
    4,
    7,
    8,
    12,
    16,
    23,
    24,
    25,
    30,
    39,
)


def _address(path: str, name: str, interface: str):
    from jeepney import DBusAddress  # imported when first used, so the rest works without it

    return DBusAddress(path, name, interface if "." in interface else f"org.a11y.atspi.{interface}")


def _properties(path: str, name: str, interface: str):
    from jeepney import Properties

    return Properties(_address(path, name, interface))


class AtspiError(Exception):
    pass


class Bus:
    """One D-Bus connection, shared by the threads one call at a time."""

    def __init__(self, connection) -> None:
        self.connection = connection
        self._lock = threading.Lock()

    def call(self, name: str, path: str, interface: str, method: str, signature: str = "", *body):
        from jeepney import new_method_call

        return self._send(new_method_call(_address(path, name, interface), method, signature or None, body))

    def get(self, name: str, path: str, interface: str, prop: str):
        return self._send(_properties(path, name, interface).get(prop))[0][1]

    def set(self, name: str, path: str, interface: str, prop: str, signature: str, value) -> None:
        self._send(_properties(path, name, interface).set(prop, signature, value))

    def _send(self, message):
        try:
            with self._lock:
                reply = self.connection.send_and_get_reply(message, timeout=TIMEOUT)
        except (TimeoutError, OSError) as e:
            raise AtspiError("the app did not answer") from e
        from jeepney import MessageType

        if reply.header.message_type == MessageType.error:
            raise AtspiError(str(reply.body[0] if reply.body else "the app refused"))
        return reply.body


def connect() -> Bus:
    """The accessibility bus, switched on if it was off. Apps publish their controls only when it is on."""
    from jeepney.io.blocking import open_dbus_connection

    try:
        session = Bus(open_dbus_connection(bus="SESSION"))
        address = session.call("org.a11y.Bus", "/org/a11y/bus", "org.a11y.Bus", "GetAddress")[0]
    except (KeyError, OSError, AtspiError) as e:
        raise AtspiError("Accessibility is not available. Install at-spi2-core and sign in to a desktop") from e
    try:
        session.set("org.a11y.Bus", "/org/a11y/bus", "org.a11y.Status", "IsEnabled", "b", True)
    except AtspiError:
        pass
    session.connection.close()
    return Bus(open_dbus_connection(bus=address))


class Node:
    """One accessible object."""

    __slots__ = ("bus", "name", "path")

    def __init__(self, bus: Bus, name: str, path: str) -> None:
        self.bus, self.name, self.path = bus, name, path

    def _call(self, interface: str, method: str, signature: str = "", *body):
        return self.bus.call(self.name, self.path, interface, method, signature, *body)

    def _get(self, interface: str, prop: str):
        return self.bus.get(self.name, self.path, interface, prop)

    def children(self) -> list[Node]:
        return [Node(self.bus, n, p) for n, p in self._call("Accessible", "GetChildren")[0] if p != NULL_PATH]

    def role(self) -> str:
        return self._call("Accessible", "GetRoleName")[0]

    def state(self) -> int:
        words = self._call("Accessible", "GetState")[0]
        return sum(word << (32 * i) for i, word in enumerate(words))

    def label(self) -> str:
        return self._get("Accessible", "Name") or ""

    def description(self) -> str:
        return self._get("Accessible", "Description") or ""

    def extents(self) -> tuple[int, int, int, int]:
        return tuple(self._call("Component", "GetExtents", "u", 0)[0])

    def text(self, most: int = 300) -> str:
        length = min(self._get("Text", "CharacterCount"), most)
        return self._call("Text", "GetText", "ii", 0, length)[0] if length else ""

    def value(self) -> float:
        return self._get("Value", "CurrentValue")

    def do_action(self) -> bool:
        if not self._get("Action", "NActions"):
            return False
        return bool(self._call("Action", "DoAction", "i", 0)[0])

    def grab_focus(self) -> bool:
        return bool(self._call("Component", "GrabFocus")[0])

    def insert(self, text: str) -> bool:
        """Put text where the caret is, taking the selection's place, without any keyboard."""
        if self._call("Text", "GetNSelections")[0]:
            start, end = self._call("Text", "GetSelection", "i", 0)[:2]
            if end > start:
                self._call("EditableText", "DeleteText", "ii", start, end)
        at = self._get("Text", "CaretOffset")
        at = max(at, 0)
        ok = bool(self._call("EditableText", "InsertText", "isi", at, text, len(text.encode()))[0])
        if ok:
            try:
                self._call("Text", "SetCaretOffset", "i", at + len(text))
            except AtspiError:
                pass
        return ok

    def pid(self) -> int:
        return self.bus.call(
            "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "GetConnectionUnixProcessID", "s", self.name
        )[0]


def desktop(bus: Bus) -> list[Node]:
    return Node(bus, *REGISTRY).children()
