"""Connection and authentication management for DBX DriveRack."""

import asyncio
import logging
import re
from collections import deque
from collections.abc import Callable

from .const import DEFAULT_PASS, DEFAULT_REQUEST_TIMEOUT, DEFAULT_USER, PORT

_LOGGER = logging.getLogger(__name__)

# Matches: verb "path" "value" (value is optional)
LINE_RE = re.compile(r'^([a-z]+)\s+"([^"]+)"(?:\s+"([^"]*)")?')


def normalize_path(path: str) -> str:
    """Return the canonical form of a protocol path.

    Clients usually send paths with a trailing backslash (``...\\CurrentPreset\\``),
    while the real PA2 echoes them back without it (``...\\CurrentPreset``).
    Every lookup (pending requests and subscriptions) goes through this function
    so both spellings match.
    """
    return path.rstrip("\\")


class PA2ConnectionError(Exception):
    """Exception raised for connection errors."""


class PA2AuthError(PA2ConnectionError):
    """Exception raised for authentication errors."""


class PA2TimeoutError(PA2ConnectionError):
    """Exception raised when the device does not answer a request in time."""


class PA2DeviceError(PA2ConnectionError):
    """Exception raised when the device answers a request with ``error``."""


class PA2Connection:
    """Class to make authenticated requests over the PA2 TCP protocol."""

    def __init__(
        self,
        host: str,
        password: str = DEFAULT_PASS,
        request_timeout: float = DEFAULT_REQUEST_TIMEOUT,
    ):
        """Initialize the connection."""
        self.host = host
        self.password = password
        self.request_timeout = request_timeout
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._online: bool = False

        # normalized path -> FIFO of futures waiting for an answer on that path.
        # A queue (not a single future) so concurrent requests on the same path
        # do not overwrite each other and hang forever.
        self._pending_requests: dict[str, deque[asyncio.Future]] = {}
        # normalized path -> callbacks for unsolicited pushes
        self._subscriptions: dict[str, list[Callable]] = {}
        self._read_task: asyncio.Task | None = None

    @property
    def is_online(self) -> bool:
        """Return True when the underlying socket is connected and writable."""
        return self._online and self._writer is not None and not self._writer.is_closing()

    def _ensure_online(self):
        """Fail fast when callers attempt an operation while offline."""
        if not self.is_online:
            raise PA2ConnectionError("Device is offline.")

    def _mark_offline(self, reason: str = "Device is offline."):
        """Mark the connection offline and fail all in-flight requests."""
        self._online = False
        for futures in self._pending_requests.values():
            for future in futures:
                if not future.done():
                    future.set_exception(PA2ConnectionError(reason))
        self._pending_requests.clear()

    async def connect(self):
        """Connect to the device and authenticate."""
        # Drop any state from a previous session (reconnect).
        if self._read_task:
            self._read_task.cancel()
            self._read_task = None
        if self._writer:
            self._writer.close()
            self._writer = None

        try:
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection(self.host, PORT), self.request_timeout
            )
        except (TimeoutError, OSError) as err:
            raise PA2ConnectionError(f"Failed to connect to {self.host}:{PORT}") from err
        self._reader, self._writer = reader, writer

        try:
            # Read the banner "HiQnet Console"
            banner = await asyncio.wait_for(reader.readline(), self.request_timeout)
            if not banner:
                raise PA2ConnectionError("Connection closed before banner.")

            # Send authentication
            auth_cmd = f'connect {DEFAULT_USER} "{self.password}"\r\n'
            writer.write(auth_cmd.encode("utf-8"))
            await writer.drain()

            # Check authentication response
            auth_resp = await asyncio.wait_for(reader.readline(), self.request_timeout)
            auth_resp_str = auth_resp.decode("utf-8").strip()
            if not auth_resp_str:
                auth_resp = await asyncio.wait_for(reader.readline(), self.request_timeout)
                auth_resp_str = auth_resp.decode("utf-8").strip()
        except TimeoutError as err:
            await self.disconnect()
            raise PA2TimeoutError("Timed out during login.") from err

        if "logged in" not in auth_resp_str:
            await self.disconnect()
            raise PA2AuthError(f"Authentication failed: {auth_resp_str}")

        # Start the background read loop
        self._online = True
        self._read_task = asyncio.create_task(self._read_loop())

    async def disconnect(self):
        """Disconnect and cleanup."""
        self._mark_offline()
        if self._read_task:
            self._read_task.cancel()
            self._read_task = None
        if self._writer:
            self._writer.close()
            try:
                await self._writer.wait_closed()
            except (ConnectionError, OSError):
                pass
            self._writer = None
        self._reader = None

    async def _write(self, cmd: str, what: str):
        if not self._writer:
            raise PA2ConnectionError("Writer is not available. Connection may be closed.")
        try:
            self._writer.write(cmd.encode("utf-8"))
            await self._writer.drain()
        except (ConnectionError, OSError) as err:
            self._mark_offline()
            raise PA2ConnectionError(f"Device went offline while sending {what}.") from err

    async def request(
        self,
        verb: str,
        path: str,
        value: str | None = None,
        wait_for_response: bool = True,
        timeout: float | None = None,
    ) -> str:
        """Send a request and wait for the device to echo the path back.

        Raises PA2DeviceError if the device answers ``error``, PA2TimeoutError if it
        does not answer within ``timeout`` seconds (default: ``request_timeout``).
        """
        self._ensure_online()

        cmd = f'{verb} "{path}"'
        if value is not None:
            cmd += f' "{value}"'
        cmd += "\r\n"

        if not wait_for_response:
            await self._write(cmd, "command")
            return ""

        key = normalize_path(path)
        future: asyncio.Future[str] = asyncio.get_running_loop().create_future()
        self._pending_requests.setdefault(key, deque()).append(future)

        try:
            await self._write(cmd, "command")
            return await asyncio.wait_for(
                future, timeout if timeout is not None else self.request_timeout
            )
        except TimeoutError as err:
            raise PA2TimeoutError(f"No answer from device for {verb} {path}") from err
        finally:
            queue = self._pending_requests.get(key)
            if queue is not None and future in queue:
                queue.remove(future)
                if not queue:
                    del self._pending_requests[key]

    async def send_asyncget(self, path: str):
        """Send a fire-and-forget request, often used for polling meters."""
        self._ensure_online()
        await self._write(f'asyncget "{path}"\r\n', "asyncget")

    def subscribe(self, path: str, callback: Callable):
        """Register a callback for unsolicited state pushes (subr)."""
        callbacks = self._subscriptions.setdefault(normalize_path(path), [])
        if callback not in callbacks:
            callbacks.append(callback)

    def unsubscribe(self, path: str, callback: Callable | None = None):
        """Remove one callback (or all callbacks) for a path."""
        key = normalize_path(path)
        if callback is None:
            self._subscriptions.pop(key, None)
            return
        callbacks = self._subscriptions.get(key, [])
        if callback in callbacks:
            callbacks.remove(callback)

    async def send_sub(self, path: str):
        """Tell the device to start pushing updates for a path."""
        self._ensure_online()
        await self._write(f'sub "{path}"\r\n', "sub")

    def _resolve_pending(self, verb: str, path: str, value: str | None):
        queue = self._pending_requests.get(path)
        while queue:
            future = queue.popleft()
            if future.done():
                # Timed out / cancelled caller: skip it, the answer belongs to the next one.
                continue
            if verb == "error":
                future.set_exception(PA2DeviceError(f"Device returned error for {path}"))
            else:
                future.set_result(value if value is not None else "")
            break
        if queue is not None and not queue:
            self._pending_requests.pop(path, None)

    def _dispatch_subscriptions(self, path: str, value: str | None):
        for callback in list(self._subscriptions.get(path, [])):
            try:
                callback(value)
            except Exception:
                # A buggy consumer callback must never take the connection down.
                _LOGGER.exception("Error in subscription callback for %s", path)

    def _handle_line(self, text: str):
        match = LINE_RE.match(text)
        if not match:
            return
        verb, raw_path, value = match.groups()
        _LOGGER.debug("RX: %s %r %r", verb, raw_path, value)
        path = normalize_path(raw_path)

        if verb in ("get", "setr", "error"):
            self._resolve_pending(verb, path, value)

        # Unsolicited pushes and replies that carry a fresh value
        if verb in ("subr", "setr", "get", "set") and value is not None:
            self._dispatch_subscriptions(path, value)

    async def _read_loop(self):
        """Continuously read lines from the device and route them."""
        try:
            if self._reader is None:
                raise PA2ConnectionError("Not connected to device.")
            while not self._reader.at_eof():
                line = await self._reader.readline()
                if not line:
                    break

                text = line.decode("utf-8", errors="replace").strip()
                if text:
                    self._handle_line(text)
        except asyncio.CancelledError:
            pass
        except Exception as e:
            # A PA2 being switched off is normal operation, not an error: the
            # caller sees the failed requests and decides how loudly to report it.
            self._mark_offline(f"Connection dropped: {e}")
            _LOGGER.debug("PA2 read loop stopped: %s", e)
        else:
            _LOGGER.debug("PA2 closed the connection")
            self._mark_offline("Connection closed by device.")
