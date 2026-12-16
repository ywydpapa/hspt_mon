import argparse
import asyncio
import logging
import os
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional

import uvicorn
from fastapi import FastAPI, HTTPException, status
from pydantic import BaseModel, Field

from app.database import get_db_connection
from app.telemetry import ensure_telemetry_tables

logger = logging.getLogger(__name__)

VIBRATION_DELTA_THRESHOLD = float(os.getenv("VIBRATION_DELTA_THRESHOLD", "0.15"))
FLUSH_INTERVAL_SECONDS = float(os.getenv("COLLECTOR_FLUSH_INTERVAL", "10.0"))
FLUSH_BATCH_SIZE = int(os.getenv("COLLECTOR_FLUSH_BATCH_SIZE", "10"))


class RawTelemetryReading(BaseModel):
    panel_code: str = Field(..., min_length=1, max_length=50)
    voltage: float = Field(..., ge=0)
    current_amp: Optional[float] = Field(default=None, ge=0)
    power_kw: Optional[float] = Field(default=None, ge=0)
    energy_kwh: float = Field(..., ge=0)
    vibration_value: float = Field(default=0.0, ge=0)
    vibration_changed: Optional[bool] = None
    temperature_c: Optional[float] = None
    measured_at: Optional[datetime] = None


class RawTelemetryBatch(BaseModel):
    items: List[RawTelemetryReading] = Field(..., min_length=1, max_length=500)


@dataclass
class _WindowAccumulator:
    switchboard_id: int
    panel_code: str
    window_start: datetime
    window_end: datetime
    voltages: List[float] = field(default_factory=list)
    temperatures: List[float] = field(default_factory=list)
    latest_energy_kwh: float = 0.0
    max_vibration: float = 0.0
    vibration_changed: bool = False
    status: str = "NORMAL"

    def add(
        self,
        *,
        voltage: float,
        energy_kwh: float,
        vibration_value: float,
        vibration_changed: bool,
        temperature_c: Optional[float],
        status_value: str,
        measured_at: datetime,
    ) -> None:
        self.voltages.append(voltage)
        if temperature_c is not None:
            self.temperatures.append(temperature_c)
        self.latest_energy_kwh = energy_kwh
        if vibration_value > self.max_vibration:
            self.max_vibration = vibration_value
        if vibration_changed:
            self.vibration_changed = True
        if status_value == "FAULT" or (status_value == "WARNING" and self.status == "NORMAL"):
            self.status = status_value
        if measured_at < self.window_start:
            self.window_start = measured_at
        if measured_at > self.window_end:
            self.window_end = measured_at


def evaluate_telemetry_status(
    *,
    voltage: float,
    vibration_value: float,
    vibration_changed: bool,
    temperature_c: Optional[float],
) -> str:
    if voltage <= 0 or vibration_value >= 2.5 or (temperature_c is not None and temperature_c >= 80.0):
        return "FAULT"
    if vibration_changed or vibration_value >= 1.0 or (temperature_c is not None and temperature_c >= 65.0):
        return "WARNING"
    return "NORMAL"


class TelemetryProcessor:
    """Receives raw switchboard measurements, detects changes, aggregates windows, and writes to MariaDB."""

    def __init__(self) -> None:
        self._last_vibration: Dict[str, float] = {}
        self._windows: Dict[str, _WindowAccumulator] = {}

    def _resolve_switchboard_id(self, cursor: Any, panel_code: str) -> Optional[int]:
        cursor.execute(
            "SELECT id FROM switchboards WHERE panel_code = %s LIMIT 1",
            (panel_code,),
        )
        row = cursor.fetchone()
        if row is None:
            return None
        return int(row["id"])

    def process_reading(self, reading: RawTelemetryReading) -> Optional[Dict[str, Any]]:
        measured_at = (reading.measured_at or datetime.now()).replace(tzinfo=None)
        prev_vibration = self._last_vibration.get(reading.panel_code)
        if reading.vibration_changed is not None:
            vibration_changed = reading.vibration_changed
        elif prev_vibration is None:
            vibration_changed = False
        else:
            vibration_changed = abs(reading.vibration_value - prev_vibration) >= VIBRATION_DELTA_THRESHOLD

        self._last_vibration[reading.panel_code] = reading.vibration_value

        computed_status = evaluate_telemetry_status(
            voltage=reading.voltage,
            vibration_value=reading.vibration_value,
            vibration_changed=vibration_changed,
            temperature_c=reading.temperature_c,
        )

        ensure_telemetry_tables()
        connection = get_db_connection()
        try:
            with connection.cursor() as cursor:
                switchboard_id = self._resolve_switchboard_id(cursor, reading.panel_code)
                if switchboard_id is None:
                    return None

                acc = self._windows.get(reading.panel_code)
                if acc is None:
                    acc = _WindowAccumulator(
                        switchboard_id=switchboard_id,
                        panel_code=reading.panel_code,
                        window_start=measured_at,
                        window_end=measured_at,
                    )
                    self._windows[reading.panel_code] = acc

                acc.add(
                    voltage=reading.voltage,
                    energy_kwh=reading.energy_kwh,
                    vibration_value=reading.vibration_value,
                    vibration_changed=vibration_changed,
                    temperature_c=reading.temperature_c,
                    status_value=computed_status,
                    measured_at=measured_at,
                )

                cursor.execute(
                    """
                    INSERT INTO switchboard_telemetry_latest (
                        switchboard_id,
                        panel_code,
                        voltage,
                        current_amp,
                        power_kw,
                        energy_kwh,
                        vibration_value,
                        vibration_changed,
                        temperature_c,
                        status,
                        sample_count,
                        measured_at
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON DUPLICATE KEY UPDATE
                        panel_code = VALUES(panel_code),
                        voltage = VALUES(voltage),
                        current_amp = VALUES(current_amp),
                        power_kw = VALUES(power_kw),
                        energy_kwh = VALUES(energy_kwh),
                        vibration_value = VALUES(vibration_value),
                        vibration_changed = VALUES(vibration_changed),
                        temperature_c = VALUES(temperature_c),
                        status = VALUES(status),
                        sample_count = VALUES(sample_count),
                        measured_at = VALUES(measured_at)
                    """,
                    (
                        switchboard_id,
                        reading.panel_code,
                        reading.voltage,
                        reading.current_amp,
                        reading.power_kw,
                        reading.energy_kwh,
                        reading.vibration_value,
                        int(vibration_changed),
                        reading.temperature_c,
                        computed_status,
                        len(acc.voltages),
                        measured_at,
                    ),
                )
            connection.commit()
        finally:
            connection.close()

        if len(acc.voltages) >= FLUSH_BATCH_SIZE:
            self.flush_windows()

        return {
            "switchboard_id": switchboard_id,
            "panel_code": reading.panel_code,
            "voltage": reading.voltage,
            "energy_kwh": reading.energy_kwh,
            "vibration_value": reading.vibration_value,
            "vibration_changed": vibration_changed,
            "status": computed_status,
            "measured_at": measured_at.isoformat(),
        }

    def flush_windows(self) -> int:
        if not self._windows:
            return 0

        pending = list(self._windows.values())
        self._windows.clear()

        ensure_telemetry_tables()
        connection = get_db_connection()
        flushed = 0
        try:
            with connection.cursor() as cursor:
                for acc in pending:
                    if not acc.voltages:
                        continue
                    avg_voltage = round(sum(acc.voltages) / len(acc.voltages), 2)
                    min_voltage = round(min(acc.voltages), 2)
                    max_voltage = round(max(acc.voltages), 2)
                    avg_temp = (
                        round(sum(acc.temperatures) / len(acc.temperatures), 2)
                        if acc.temperatures
                        else None
                    )
                    cursor.execute(
                        """
                        INSERT INTO switchboard_telemetry_logs (
                            switchboard_id,
                            panel_code,
                            avg_voltage,
                            min_voltage,
                            max_voltage,
                            energy_kwh,
                            max_vibration,
                            vibration_changed,
                            avg_temperature_c,
                            status,
                            sample_count,
                            window_start,
                            window_end
                        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        """,
                        (
                            acc.switchboard_id,
                            acc.panel_code,
                            avg_voltage,
                            min_voltage,
                            max_voltage,
                            acc.latest_energy_kwh,
                            acc.max_vibration,
                            int(acc.vibration_changed),
                            avg_temp,
                            acc.status,
                            len(acc.voltages),
                            acc.window_start,
                            acc.window_end,
                        ),
                    )
                    flushed += 1
            connection.commit()
        finally:
            connection.close()

        return flushed


processor = TelemetryProcessor()


async def _periodic_flush_loop() -> None:
    while True:
        await asyncio.sleep(FLUSH_INTERVAL_SECONDS)
        try:
            flushed = processor.flush_windows()
            if flushed:
                logger.info("Flushed %d telemetry windows to MariaDB.", flushed)
        except Exception:
            logger.exception("Failed to flush telemetry windows.")


@asynccontextmanager
async def _lifespan(_: FastAPI):
    ensure_telemetry_tables()
    task = asyncio.create_task(_periodic_flush_loop())
    try:
        yield
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        processor.flush_windows()


collector_app = FastAPI(
    title="hspt_mon Telemetry Collector",
    description="Dedicated process for receiving, organizing, and storing switchboard telemetry.",
    lifespan=_lifespan,
)


@collector_app.get("/health")
def collector_health() -> Dict[str, str]:
    return {"status": "ok", "service": "telemetry-collector"}


@collector_app.post("/ingest", status_code=status.HTTP_202_ACCEPTED)
def ingest_single(reading: RawTelemetryReading) -> Dict[str, Any]:
    result = processor.process_reading(reading)
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Unknown switchboard panel_code: {reading.panel_code}",
        )
    return {"accepted": True, "processed": result}


@collector_app.post("/ingest/batch", status_code=status.HTTP_202_ACCEPTED)
def ingest_batch(batch: RawTelemetryBatch) -> Dict[str, Any]:
    processed: List[Dict[str, Any]] = []
    unknown_codes: List[str] = []

    for item in batch.items:
        result = processor.process_reading(item)
        if result is None:
            unknown_codes.append(item.panel_code)
        else:
            processed.append(result)

    return {
        "accepted_count": len(processed),
        "unknown_panel_codes": unknown_codes,
    }


@collector_app.post("/flush")
def flush_now() -> Dict[str, int]:
    flushed = processor.flush_windows()
    return {"flushed_windows": flushed}


def main() -> None:
    parser = argparse.ArgumentParser(description="Run dedicated switchboard telemetry collector.")
    parser.add_argument("--host", default=os.getenv("COLLECTOR_HOST", "0.0.0.0"))
    parser.add_argument("--port", type=int, default=int(os.getenv("COLLECTOR_PORT", "8001")))
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    uvicorn.run(collector_app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
