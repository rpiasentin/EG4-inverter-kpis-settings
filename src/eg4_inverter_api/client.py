if __name__ == "__main__":
    import sys
    import os

    sys.path.insert(
        0, os.path.abspath(os.path.join(os.path.dirname(__file__), "../.."))
    )

import asyncio
import logging
import json
import re
import aiohttp

from eg4_inverter_api.exceptions import EG4APIError, EG4AuthError

from eg4_inverter_api.constants import (
    INVERTER_BATTERY_ENDPOINT,
    INVERTER_ENERGY_ENDPOINT,
    INVERTER_RUNTIME_ENDPOINT,
    LOGIN_ENDPOINT,
    INVERTER_PARAMETER_READ,
    INVERTER_PARAMETER_WRITE,
)

from eg4_inverter_api.models import (
    APIResponse,
    BatteryData,
    BatteryUnit,
    EnergyData,
    Inverter,
    RuntimeData,
    InverterParameters,
)


class EG4InverterAPI:
    """Asynchronous EG4 API client."""

    def __init__(
        self, username, password, serialNum=None, base_url=None, session=None, timeout_seconds: int = 30
    ) -> None:
        self._username = username
        self._password = password
        self._session = session
        self._provided_session = self._session is not None
        self._inverters = []
        self._serialNum = serialNum
        self._base_url = base_url or "https://monitor.eg4electronics.com"
        self._ignore_ssl = False
        self._timeout = timeout_seconds
        self._request_headers = {
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json",
        }

        # Endpoint references
        self._login_url = f"{self._base_url}{LOGIN_ENDPOINT}"
        self._inverter_runtime_url = f"{self._base_url}{INVERTER_RUNTIME_ENDPOINT}"
        self._inverter_energy_url = f"{self._base_url}{INVERTER_ENERGY_ENDPOINT}"
        self._inverter_battery_url = f"{self._base_url}{INVERTER_BATTERY_ENDPOINT}"
        self._inverter_parameter_read = f"{self._base_url}{INVERTER_PARAMETER_READ}"
        self._inverter_parameter_write = f"{self._base_url}{INVERTER_PARAMETER_WRITE}"

    async def _get_session(self):
        """Initialize an aiohttp session."""
        do_ssl = not self._ignore_ssl
        if not do_ssl and self._provided_session:
            # must use new session..sorry
            logging.warning("Need to use custom session to bypass SSL verification")
            self._session = None
            self._provided_session = False

        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(
                connector=aiohttp.TCPConnector(ssl=do_ssl),
                headers=self._request_headers,
                timeout=aiohttp.ClientTimeout(total=self._timeout),
            )

        return self._session

    async def login(self, ignore_ssl=False) -> None:
        """Authenticate and retrieve session cookie."""
        self._ignore_ssl = ignore_ssl
        session = await self._get_session()

        payload = f"account={self._username}&password={self._password}"
        async with session.post(
            self._login_url, data=payload, headers=self._request_headers
        ) as response:
            if response.status == 200:
                inverter_data = await response.json()
                if (
                    "success" not in inverter_data
                    or inverter_data["success"] is not True
                ):
                    raise EG4AuthError("Login failed. Please check your credentials.")
                self._inverters = self._extract_inverters(inverter_data)
                logging.info(f"Login successful for user {self._username}")
            else:
                raise EG4AuthError("Login failed. Please check your credentials.")

    def _extract_inverters(self, data):
        """Extract available inverters from the login response."""
        inverters = []

        for plant in data.get("plants", []):
            plantId = plant.get("plantId")
            plant_name = plant.get("name")
            for inverter in plant.get("inverters", []):
                inverter = Inverter(
                    plantId=plantId,
                    plantName=plant_name,
                    captureExtra=True,
                    **inverter,
                )
                inverters.append(inverter)

        if not inverters:
            raise EG4APIError("No inverters found in the response data.")

        return inverters

    async def _request(self, method, url, payload=None):
        """Unified async request method with automatic reauthentication."""
        session = await self._get_session()

        headers = self._request_headers if method != "GET" else {}
        async with session.request(
            method, url, headers=headers, data=payload
        ) as response:
            if response.status == 401:
                await self.login()  # Re-authenticate on 401
                async with session.request(
                    method, url, headers=headers, data=payload
                ) as retry_response:
                    if retry_response.status != 200:
                        raise EG4APIError(
                            f"API request failed: {retry_response.status}"
                        )
                    return await retry_response.json()

            if response.status != 200:
                raise EG4APIError(
                    f"API request failed: {response.status} - {await response.text()}"
                )

            return await response.json()

    async def _request_with_retry(self, method, url, payload=None, *, retries: int = 2, backoff: float = 0.5):
        """Wrapper around _request with simple retries on transient failures.

        Retries on aiohttp/asyncio timeouts and 5xx API errors surfaced via EG4APIError.
        Writes should call _request directly to avoid duplicating side effects.
        """
        attempt = 0
        last_exc = None
        while attempt <= retries:
            try:
                return await self._request(method, url, payload)
            except Exception as e:
                text = str(e)
                # Heuristic: retry on 5xx or timeouts
                transient = False
                if any(code in text for code in (" 500", " 502", " 503", " 504")):
                    transient = True
                try:
                    import asyncio as _asyncio
                    import aiohttp as _aiohttp
                    if isinstance(e, (_asyncio.TimeoutError,)):
                        transient = True
                    if isinstance(e, _aiohttp.ClientError):
                        transient = True
                except Exception:
                    pass
                if not transient or attempt == retries:
                    raise
                last_exc = e
                await asyncio.sleep(backoff * (2 ** attempt))
                attempt += 1

    async def get_inverter_runtime_async(self, captureExtra=True):
        """Retrieve inverter runtime data."""
        payload = f"serialNum={self._serialNum}"
        response = await self._request_with_retry("POST", self._inverter_runtime_url, payload)

        if response.get("success"):
            return RuntimeData(captureExtra=captureExtra, **response)
        else:
            return APIResponse(success=False, error_message=response.get("error"))

    async def get_inverter_energy_async(self, captureExtra=True):
        """Retrieve inverter energy data."""
        payload = f"serialNum={self._serialNum}"
        response = await self._request_with_retry("POST", self._inverter_energy_url, payload)
        if response.get("success"):
            return EnergyData(captureExtra=captureExtra, **response)
        else:
            return APIResponse(success=False, error_message=response.get("error"))

    async def get_inverter_battery_async(self, captureExtra=True):
        """Retrieve inverter battery data."""
        payload = f"serialNum={self._serialNum}"
        response = await self._request_with_retry("POST", self._inverter_battery_url, payload)

        if response.get("success"):
            # Extract battery units
            units_raw = response.get("batteryArray", []) or []
            battery_units = [
                BatteryUnit(captureExtra=captureExtra, **unit) for unit in units_raw
            ]

            # Include all other top-level fields
            payload = dict(response)
            payload.pop("batteryArray", None)
            return BatteryData(captureExtra=captureExtra, battery_units=battery_units, **payload)
        else:
            return APIResponse(success=False, error_message=response.get("error"))

    async def read_settings_async(self):
        """Read inverter settings across multiple register ranges concurrently."""
        inverterParameters = InverterParameters()

        start_registers = [0, 127, 240, 500, 2000, 5000]

        async def _read_one(start_register: int):
            payload = (
                f"inverterSn={self._serialNum}&startRegister={start_register}"
                f"&pointNumber=127&autoRetry=true"
            )
            return await self._request_with_retry("POST", self._inverter_parameter_read, payload)

        # Fire requests concurrently to avoid cumulative timeouts
        tasks = [asyncio.create_task(_read_one(sr)) for sr in start_registers]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        any_success = False
        for res in results:
            if isinstance(res, Exception):
                continue
            if res.get("success"):
                inverterParameters.from_dict(res)
                any_success = True

        if not any_success:
            # Return a typed error if everything failed
            raise EG4APIError("Failed to read any settings range")

        return inverterParameters

    async def write_setting_async(self, hold_param, value_text):
        """Write a single inverter setting."""
        payload = f"inverterSn={self._serialNum}&holdParam={hold_param}&valueText={value_text}&clientType=WEB&remoteSetType=NORMAL"
        response = await self._request("POST", self._inverter_parameter_write, payload)
        return response.get("success")

    # --------- SETTINGS HELPERS ---------
    async def read_settings_ranges_async(self, start_registers=None, point_number: int = 127):
        """Read inverter settings over specific register start positions.

        Returns an InverterParameters populated with values from the requested ranges.
        """
        start_registers = start_registers or [0, 127, 240, 500, 2000, 5000]
        inverterParameters = InverterParameters()

        async def _read_one(start_register: int):
            payload = (
                f"inverterSn={self._serialNum}&startRegister={start_register}"
                f"&pointNumber={point_number}&autoRetry=true"
            )
            return await self._request_with_retry("POST", self._inverter_parameter_read, payload)

        tasks = [asyncio.create_task(_read_one(sr)) for sr in start_registers]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        any_success = False
        for res in results:
            if isinstance(res, Exception):
                continue
            if res.get("success"):
                inverterParameters.from_dict(res)
                any_success = True

        if not any_success:
            raise EG4APIError("Failed to read provided settings ranges")

        return inverterParameters

    async def read_settings_quick_async(self):
        """Quickly read settings, stopping once key voltages are found.

        Targets keys matching:
        - Float charge voltage (contains: float + volt)
        - Charge voltage (contains: charge + volt) [covers bulk/absorb]
        - PV start voltage (contains: pv + start + volt)

        Returns: dict of matched key->value pairs.
        """
        desired = {
            "float_voltage": ("float", "volt"),
            "charge_voltage": ("charge", "volt"),
            "pv_start_voltage": ("pv", "start", "volt"),
        }

        def match_categories(d: dict):
            found = {k: None for k in desired.keys()}
            for key, value in d.items():
                k = str(key).lower()
                for cat, tokens in desired.items():
                    if all(t in k for t in tokens):
                        # Prefer the first match; keep it stable
                        if found[cat] is None:
                            found[cat] = (key, value)
            return found

        start_order = [0, 127, 240, 500, 2000, 5000]
        params = InverterParameters()
        matches: dict = {}

        for start in start_order:
            payload = (
                f"inverterSn={self._serialNum}&startRegister={start}"
                f"&pointNumber=127&autoRetry=true"
            )
            response = await self._request_with_retry("POST", self._inverter_parameter_read, payload)
            if not response.get("success"):
                raise EG4APIError(response.get("error") or "Failed to read settings")
            params.from_dict(response)

            # Build a plain dict of params (omit bookkeeping if any snuck in)
            pdict = {k: v for k, v in params.to_dict().items() if k not in {"success"}}
            found = match_categories(pdict)
            # Merge found into matches
            for cat, kv in found.items():
                if kv is not None and cat not in matches:
                    key, value = kv
                    matches[cat] = (key, value)

            if len(matches) == len(desired):
                break

        # Build final map from what we found
        flat: dict = {}
        for cat, kv in matches.items():
            if kv is None:
                continue
            key, value = kv
            flat[key] = value

        # Also include any additional charge-voltage style keys if visible
        # (e.g., absorb/bulk charge voltage) while avoiding duplicates.
        pdict_all = {k: v for k, v in params.to_dict().items() if k not in {"success"}}
        for k, v in pdict_all.items():
            kl = str(k).lower()
            if ("charge" in kl and "volt" in kl) and ("float" not in kl):
                if k not in flat:
                    flat[k] = v
        return flat

    async def read_settings_raw_async(self, start_registers=None, point_number: int = 127):
        """Return the raw responses for settings register blocks.

        Useful for debugging exact field names and shapes. Returns a list of
        dicts, one per start register: {"startRegister": <int>, "response": <json>}.
        """
        start_registers = start_registers or [0, 127, 240, 500, 2000, 5000]
        raws = []
        for start in start_registers:
            payload = (
                f"inverterSn={self._serialNum}&startRegister={start}"
                f"&pointNumber={point_number}&autoRetry=true"
            )
            resp = await self._request_with_retry("POST", self._inverter_parameter_read, payload)
            raws.append({"startRegister": start, "response": resp})
        return raws

    async def close(self):
        """Close the aiohttp session when done."""
        if self._session:
            await self._session.close()

    # --------- SYNC WRAPPERS ---------
    def get_inverter_runtime(self, captureExtra=True):
        """Sync wrapper for inverter runtime data."""
        return asyncio.run(self.get_inverter_runtime_async(captureExtra))

    def get_inverter_energy(self, captureExtra=True):
        """Sync wrapper for inverter energy data."""
        return asyncio.run(self.get_inverter_energy_async(captureExtra))

    def get_inverter_battery(self, captureExtra=True):
        """Sync wrapper for inverter battery data."""
        return asyncio.run(self.get_inverter_battery_async(captureExtra))

    def read_settings(self):
        """Sync wrapper for inverter battery data."""
        return asyncio.run(self.read_settings_async())

    def write_settings(self, hold_param, value_text):
        """Sync wrapper for inverter battery data."""
        return asyncio.run(self.write_setting_async(hold_param, value_text))

    # --------- SYNC FUNCTIONS  ---------
    def get_inverters(self):
        """Show the list of inverters."""
        return self._inverters

    def set_selected_inverter(
        self, plantId=None, serialNum=None, inverterIndex=None
    ) -> None:
        """Set the plantId and serialNum."""
        # TODO: handle serialNum without plant (discover plant)
        if serialNum is not None:
            self._serialNum = serialNum
            matches = [x for x in self._inverters if x.serialNum == serialNum]
            if len(matches) > 0:
                inv = matches[0]
                self._plantId = inv.plantId
        elif inverterIndex is not None and len(self._inverters) > inverterIndex:
            inverter = self._inverters[inverterIndex]
            self._plantId = inverter.plantId
            self._serialNum = inverter.serialNum
        else:
            raise EG4APIError("No Inverter or Plant/Serial selection")

    def get_selected_inverter(self) -> Inverter:
        """retrieve the selected inverter"""
        inverter = [x for x in self._inverters if x.serialNum == self._serialNum]
        if len(inverter) == 1:
            return inverter[0]
        return None
