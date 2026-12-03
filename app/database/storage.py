"""Держатель состояния БД. Не импортирует sqlalchemy, чтобы бот жил даже без драйверов."""


class Storage:
    def __init__(self) -> None:
        self.repo = None
        self.engine = None
        self.state = "off"  # off / starting / ready / failed
