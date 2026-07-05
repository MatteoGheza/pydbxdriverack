"""Connection and authentication management for DBX DriveRack."""

import asyncio
import logging
import re
from typing import Callable, Optional, Union

from .const import DEFAULT_PASS, DEFAULT_USER, PORT

_LOGGER = logging.getLogger(__name__)

# Matches: verb "path" "value" (value is optional)
LINE_RE = re.compile(r'^([a-z]+)\s+"([^"]+)"(?:\s+"([^"]*)")?')


class PA2ConnectionError(Exception):
    """Exception raised for connection errors."""


class PA2AuthError(PA2ConnectionError):
    """Exception raised for authentication errors."""


class PA2Connection:
    """Class to make authenticated requests over the PA2 TCP protocol."""

    def __init__(self, host: str, password: str = DEFAULT_PASS):
        """Initialize the connection."""
        self.host = host
        self.password = password
        self._reader: Optional[asyncio.StreamReader] = None
        self._writer: Optional[asyncio.StreamWriter] = None
        self._online: bool = False

        self._pending_requests: dict[str, asyncio.Future] = {}
        self._subscriptions: dict[str, Callable] = {}
        self._read_task: Optional[asyncio.Task] = None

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
        for future in self._pending_requests.values():
            if not future.done():
                future.set_exception(PA2ConnectionError(reason))
        self._pending_requests.clear()

    async def connect(self):
        """Connect to the device and authenticate."""
        try:
            self._reader, self._writer = await asyncio.open_connection(self.host, PORT)
        except OSError as err:
            raise PA2ConnectionError(f"Failed to connect to {self.host}:{PORT}") from err

        # Read the banner "HiQnet Console"
        banner = await self._reader.readline()
        if not banner:
            raise PA2ConnectionError("Connection closed before banner.")

        # Send authentication
        auth_cmd = f'connect {DEFAULT_USER} "{self.password}"\r\n'
        self._writer.write(auth_cmd.encode("utf-8"))
        await self._writer.drain()

        # Check authentication response
        auth_resp = await self._reader.readline()
        auth_resp_str = auth_resp.decode("utf-8").strip()
        if not auth_resp_str:
            auth_resp = await self._reader.readline()
            auth_resp_str = auth_resp.decode("utf-8").strip()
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
            await self._writer.wait_closed()
            self._writer = None
        self._reader = None

    async def request(
        self, verb: str, path: str, value: Optional[str] = None, wait_for_response: bool = True
    ) -> Union[str, asyncio.Future[str]]:
        """Send a request and wait for a response."""
        self._ensure_online()

        future: asyncio.Future[str] = asyncio.get_running_loop().create_future()
        # In this protocol, the device echoes back the path. We use the path to resolve futures.
        self._pending_requests[path] = future

        cmd = f'{verb} "{path}"'
        if value is not None:
            cmd += f' "{value}"'
        cmd += "\r\n"

        if not self._writer:
            raise PA2ConnectionError("Writer is not available. Connection may be closed.")

        try:
            self._writer.write(cmd.encode("utf-8"))
            await self._writer.drain()
        except (ConnectionError, OSError) as err:
            self._mark_offline()
            raise PA2ConnectionError("Device went offline while sending command.") from err

        # Wait for the background loop to resolve the future
        if wait_for_response:
            return await future
        return ""

    async def send_asyncget(self, path: str):
        """Send a fire-and-forget request, often used for polling meters."""
        self._ensure_online()

        cmd = f'asyncget "{path}"\r\n'

        if not self._writer:
            raise PA2ConnectionError("Writer is not available. Connection may be closed.")

        try:
            self._writer.write(cmd.encode("utf-8"))
            await self._writer.drain()
        except (ConnectionError, OSError) as err:
            self._mark_offline()
            raise PA2ConnectionError("Device went offline while sending asyncget.") from err

    def subscribe(self, path: str, callback: Callable):
        """Register a callback for unsolicited state pushes (subr)."""
        self._subscriptions[path] = callback

    async def send_sub(self, path: str):
        """Tell the device to start pushing updates for a path."""
        self._ensure_online()

        if not self._writer:
            raise PA2ConnectionError("Writer is not available. Connection may be closed.")

        cmd = f'sub "{path}"\r\n'
        try:
            self._writer.write(cmd.encode("utf-8"))
            await self._writer.drain()
        except (ConnectionError, OSError) as err:
            self._mark_offline()
            raise PA2ConnectionError("Device went offline while subscribing.") from err

    async def _read_loop(self):
        """Continuously read lines from the device and route them."""
        try:
            if self._reader is None:
                raise PA2ConnectionError("Not connected to device.")
            while not self._reader.at_eof():
                line = await self._reader.readline()
                if not line:
                    break

                text = line.decode("utf-8").strip()
                if not text:
                    continue

                match = LINE_RE.match(text)
                if match:
                    verb, path, value = match.groups()
                    # Debug print to see what the device is actually sending back
                    # print(f"DEBUG: RX: {verb} '{path}' '{value}'")

                    # Normalize the path for matching (strip trailing slashes)
                    normalized_path = path.rstrip("\\")

                    if verb in ("get", "setr", "error"):
                        # Match against normalized keys
                        for key in list(self._pending_requests.keys()):
                            if key.rstrip("\\") == normalized_path:
                                if verb == "error":
                                    self._pending_requests[key].set_exception(
                                        PA2ConnectionError(f"Err: {value}")
                                    )
                                else:
                                    self._pending_requests[key].set_result(value)
                                del self._pending_requests[key]
                                break

                    # Handle unsolicited pushes and polled meter returns
                    if verb in ("subr", "setr", "get", "set"):
                        if path in self._subscriptions:
                            self._subscriptions[path](value)
        except asyncio.CancelledError:
            pass
        except Exception as e:
            self._mark_offline(f"Connection dropped: {e}")
            _LOGGER.error("Error in PA2 read loop: %s", e)
        else:
            self._mark_offline("Connection closed by device.")
