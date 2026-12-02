"""Regressões das correções de revisão do firmware (docs/revisao_firmware_testes_2026-11-12.md).

Conferem o código-fonte; não substituem o build PlatformIO nem o ensaio com a placa.
"""
from __future__ import annotations

from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
MAIN = (ROOT / "firmware/main/main.cpp").read_text(encoding="utf-8")
PINOUT = (ROOT / "firmware/main/pinout_config.h").read_text(encoding="utf-8")
IOT = (ROOT / "firmware/communication/iot_transport.cpp").read_text(encoding="utf-8")


def _setup_body() -> str:
    start = MAIN.index("void setup(void)")
    return MAIN[start:MAIN.index("void loop(void)", start)]


def test_lcd_hardware_is_disabled_by_default_and_overridable():
    assert re.search(r"#ifndef MOTIONLAB_LCD_HW_ENABLED\s+#define MOTIONLAB_LCD_HW_ENABLED 0\s+#endif", PINOUT)


def test_lcd_init_and_boot_animation_only_run_when_hardware_enabled():
    setup = _setup_body()
    guard = setup.index("#if MOTIONLAB_LCD_HW_ENABLED")
    end = setup.index("#endif", guard)
    for call in ("lcd_ctx_init(", "lcd_ctx_load_default_glyphs(", "lcd_play_boot_animation("):
        assert guard < setup.index(call) < end, call
    # O quadro virtual continua sendo montado para o notebook, mesmo sem LCD físico.
    assert "lcd_format_pet_frame(&g_shared_pet_state" in setup[end:]


def test_lcd_task_is_only_created_when_hardware_enabled():
    setup = _setup_body()
    task = setup.index("TaskLcdDisplay,")
    guard = setup.rindex("#if MOTIONLAB_LCD_HW_ENABLED", 0, task)
    assert guard < task < setup.index("#endif", task)
    # A própria tarefa e o driver só são compilados com LCD físico.
    definition = MAIN.index("static void TaskLcdDisplay(void *param)")
    assert MAIN.rindex("#if MOTIONLAB_LCD_HW_ENABLED", 0, definition) > MAIN.rindex("#endif", 0, definition)
    assert "#if MOTIONLAB_LCD_HW_ENABLED\nstatic LCDDriverContext g_lcd_drv;" in MAIN


def test_serial_task_builds_the_notebook_frame_without_lcd_hardware():
    serial = MAIN[MAIN.index("static void TaskSerialComm"):MAIN.index("static void TaskLcdDisplay")]
    sync = serial[serial.index("if (send_pet_sync) {"):]
    guard = sync.index("#if !MOTIONLAB_LCD_HW_ENABLED")
    assert guard < sync.index("compose_display_frame(") < sync.index("jsonl_serialize_lcd_frame(")
    # A tarefa do LCD, quando existe, usa a mesma montagem.
    lcd_task = MAIN[MAIN.index("static void TaskLcdDisplay"):]
    assert "compose_display_frame(visual_frame_idx, &frame_buf);" in lcd_task[:lcd_task.index("vTaskDelayUntil")]


def test_setup_checks_rtos_primitives_before_creating_tasks():
    setup = _setup_body()
    check = setup.index("if (!g_state_mutex || !g_q_sensor_infer")
    assert check < setup.index("xTaskCreatePinnedToCore(")
    for handle in ("g_q_sensor_tx", "g_q_gesture_pet", "g_q_gesture_tx", "g_q_cmd_pet", "g_q_pet_reply_tx"):
        assert f"!{handle}" in setup[check:setup.index("return;", check)]


def test_iot_network_task_runs_on_the_wifi_core():
    call = IOT[IOT.index("xTaskCreateStaticPinnedToCore(network_task"):]
    call = call[:call.index(")) {")]
    assert "PRO_CPU_NUM" in call and "APP_CPU_NUM" not in call
    # Sensores e inferência continuam no APP_CPU.
    assert MAIN.count("APP_CPU_NUM") >= 5


def _define(text: str, name: str) -> str:
    return re.search(rf'#define\s+{name}\s+"([^"]*)"', text).group(1)


def test_diag_status_buffer_fits_the_worst_case_diag_line():
    # Com 384 bytes o DIAG real (~395 caracteres) perdia o campo final `mode=`.
    body = MAIN[MAIN.index("static void format_diag_status("):]
    body = body[:body.index("\n}\n")]
    literals = re.findall(r'jw_puts\(&w, "([^"]*)"\)', body)
    model = (ROOT / "firmware/gestures/tinyml_model.h").read_text(encoding="utf-8")
    worst = (
        sum(len(s) for s in literals)
        + 10 * body.count("jw_put_u32(")  # uint32 com até 10 dígitos
        + len(_define(PINOUT, "MOTIONPET_FW_VERSION"))
        + len(_define(PINOUT, "MOTIONPET_PINOUT_STATUS"))
        + len("off")
        + len(_define(model, "TINYML_MODEL_NAME"))
        + len(_define(model, "TINYML_EXPERIMENTAL_STATUS"))
        + 19  # g_active_mode[20]
    )
    size = int(re.search(r"static char status_buf\[(\d+)\];", MAIN).group(1))
    assert worst < size, (worst, size)
