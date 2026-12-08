"""Активный профиль устройства, переключение режимов и PIN.

Яндекс не гарантирует определение говорящего по голосу, поэтому режим
переключается вручную, а взрослые режимы защищены PIN. Состояние хранится
в памяти процесса: после перезапуска сервиса режим сбрасывается на безопасный.
"""
import hmac
import re
import time
from dataclasses import dataclass

from app.core.router import Intent
from app.core.settings import Settings
from app.core.text import extract_digits, norm
from app.profiles.modes import DEFAULT_MEMBERS, Member

MAX_FAILS = 3
LOCK_SECONDS = 300
CANCEL_PHRASES = {"отмена", "отмени", "не надо", "стоп", "забудь"}


@dataclass
class ProfileState:
    slot: str
    adult_until: float = 0.0
    awaiting: str | None = None
    fails: int = 0
    locked_until: float = 0.0
    epoch: int = 0


class ProfileManager:
    def __init__(self, settings: Settings, clock=time.monotonic):
        self.settings = settings
        self._clock = clock
        self._states: dict[str, ProfileState] = {}
        self.members: dict[str, Member] = {
            slot: Member(slot=slot, name=name, role=role) for slot, name, role in DEFAULT_MEMBERS
        }

    # --- участники ---
    def set_members(self, rows: list[dict]) -> None:
        loaded = {
            r["slot"]: Member(
                slot=r["slot"], name=r["name"], role=r["role"], id=r["id"],
                settings=dict(r.get("settings") or {}),
            )
            for r in rows
        }
        if loaded:
            self.members = loaded

    def _default_slot(self) -> str:
        return "child1" if self.settings.default_role == "child" else "guest"

    def _state(self, device_key: str) -> ProfileState:
        st = self._states.get(device_key)
        if st is None:
            if len(self._states) >= 200:
                self._states.pop(next(iter(self._states)))
            st = self._states[device_key] = ProfileState(slot=self._default_slot())
        return st

    def current(self, device_key: str) -> Member:
        """Текущий профиль. Взрослый режим гаснет после простоя (скользящее окно)."""
        st = self._state(device_key)
        now = self._clock()
        member = self.members[st.slot]
        if member.role == "adult":
            if st.adult_until <= now:
                st.slot = self._default_slot()
                st.epoch += 1
                member = self.members[st.slot]
            else:
                st.adult_until = now + self.settings.adult_unlock_minutes * 60
        return member

    def epoch(self, device_key: str) -> int:
        return self._state(device_key).epoch

    def is_valid(self, device_key: str, slot: str, epoch: int) -> bool:
        st = self._states.get(device_key)
        if st is None or st.slot != slot or st.epoch != epoch:
            return False
        member = self.members.get(slot)
        if member is None:
            return False
        return member.role != "adult" or st.adult_until > self._clock()

    # --- команды ---
    def handle(self, device_key: str, raw: str, intent: Intent | None) -> str | None:
        st = self._state(device_key)
        now = self._clock()

        if st.awaiting:
            if norm(raw) in CANCEL_PHRASES:
                st.awaiting = None
                return "Хорошо, остаёмся в текущем режиме."
            digits = extract_digits(raw)
            if digits:
                return self._check_pin(st, digits, now)
            st.awaiting = None

        if intent is None:
            return None
        if intent.kind == "status":
            member = self.current(device_key)
            role_label = "взрослый" if member.role == "adult" else "детский" if member.role == "child" else "гостевой"
            return f"Сейчас активен профиль: {member.name}. Режим: {role_label}."
        if intent.kind == "exit":
            st.slot, st.adult_until, st.awaiting = self._default_slot(), 0.0, None
            st.epoch += 1
            member = self.members[st.slot]
            return f"Вышли из взрослого режима. Сейчас активен профиль: {member.name}."
        if intent.kind == "switch":
            return self._switch(st, intent.target, now)
        return None

    def _switch(self, st: ProfileState, slot: str, now: float) -> str:
        if slot == "child_unspecified":
            return "Уточните, пожалуйста: включить профиль Вики или Саши?"
        member = self.members.get(slot)
        if member is None:
            return "Такого режима нет."
        if member.role != "adult":
            st.slot, st.adult_until, st.awaiting = slot, 0.0, None
            st.epoch += 1
            if member.role == "child":
                return f"Включаю детский режим. Сейчас активен профиль: {member.name}."
            return "Включаю режим гостя."
        if not self.settings.adult_pin:
            return "Взрослый режим не настроен. Задайте PIN в настройках сервера."
        if st.locked_until > now:
            return "Слишком много неверных попыток. Попробуйте позже."
        if st.slot == slot and st.adult_until > now:
            return f"Вы уже в режиме: {member.name}."
        st.awaiting = slot
        return "Назовите PIN-код."

    def _check_pin(self, st: ProfileState, digits: str, now: float) -> str:
        slot, st.awaiting = st.awaiting, None
        pin = re.sub(r"\D", "", self.settings.adult_pin)
        if pin and hmac.compare_digest(digits.encode(), pin.encode()):
            st.slot, st.fails = slot, 0
            st.adult_until = now + self.settings.adult_unlock_minutes * 60
            st.epoch += 1
            return f"Готово. Активен профиль: {self.members[slot].name}."
        st.fails += 1
        if st.fails >= MAX_FAILS:
            st.fails, st.locked_until = 0, now + LOCK_SECONDS
            return "Неверный PIN. Попытки закончились, подождите пять минут."
        st.awaiting = slot
        return "Неверный PIN. Повторите или скажите «отмена»."
