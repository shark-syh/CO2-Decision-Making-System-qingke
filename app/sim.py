"""确定性的教室模型：样例生成器与模拟装置共用。

单区质量平衡 + 一阶温度/湿度模型，参数取方案文档（179 m³、420 ppm 本底、
人均 0.019 m³/h）。按课表切换人数与开窗状态，所以曲线看着像一天真实的教室。

它只是"能画出合理曲线的假数据"，永远不能当成实测数据提交——
界面按 docs/decisions.md D4 给这类数据打"非实测"水印。
"""

from __future__ import annotations

from datetime import datetime

V = 179.0          # 教室容积 m³
C_OUT = 420.0      # 室外本底 ppm
G_PERSON = 0.019   # 人均 CO₂ 呼出 m³/h
Q_CLOSED = 200.0   # 关窗渗透换气 m³/h
Q_OPEN = 1500.0    # 对侧开窗 m³/h

# (起始分钟, 结束分钟, 人数, 是否开窗) —— 一节 45 分钟 + 15 分钟课间
SCHEDULE: tuple[tuple[int, int, int, bool], ...] = (
    (0, 450, 0, False),      # 00:00-07:30 空教室
    (450, 480, 4, False),    # 07:30-08:00 早到
    (480, 525, 45, False),   # 08:00-08:45 第一节
    (525, 540, 0, True),     # 08:45-09:00 课间开窗
    (540, 585, 45, False),   # 09:00-09:45
    (585, 615, 0, True),     # 09:45-10:15 大课间
    (615, 660, 45, False),   # 10:15-11:00
    (660, 670, 0, True),     # 11:00-11:10
    (670, 715, 45, False),   # 11:10-11:55
    (715, 730, 0, True),     # 11:55-12:10 午休开窗
    (730, 770, 8, False),    # 12:10-12:50 午休留人
    (770, 790, 0, True),     # 12:50-13:10
    (790, 835, 45, False),   # 13:10-13:55
    (835, 850, 0, True),     # 13:55-14:10
    (850, 895, 45, False),   # 14:10-14:55
    (895, 925, 0, True),     # 14:55-15:25
    (925, 970, 45, False),   # 15:25-16:10
    (970, 985, 0, True),     # 16:10-16:25
    (985, 1030, 45, False),  # 16:25-17:10
    (1030, 1105, 0, True),   # 17:10-18:25 清场开窗
    (1105, 1150, 30, False), # 18:25-19:10 晚自习
    (1150, 1200, 30, False), # 19:10-20:00
    (1200, 1440, 0, False),  # 20:00-24:00
)


def schedule(minute: int) -> tuple[int, bool]:
    """返回一天中第 ``minute`` 分钟的（人数, 是否开窗）。"""
    for start, end, people, window in SCHEDULE:
        if start <= minute < end:
            return people, window
    return 0, False


class Room:
    """把一节课的 CO₂/温度/湿度演进成一条可读的曲线。"""

    def __init__(self, co2: float = 480.0, temp: float = 19.2, rh: float = 44.0) -> None:
        self.co2 = co2
        self.temp = temp
        self.rh = rh

    def step(self, people: int, window: bool) -> None:
        q = Q_OPEN if window else Q_CLOSED
        self.co2 += (people * G_PERSON * 1e6 + q * (C_OUT - self.co2)) / V / 60.0
        self.co2 = min(5000.0, max(400.0, self.co2))

        # 无取暖教室：关窗时人体把平衡温度抬高，开窗时向室外掉，掉完靠人慢慢攒回来
        if window:
            t_target, k_t, rh_target, k_h = 8.0, 0.5, 32.0, 0.6
        else:
            t_target = 16.0 + 6.5 * min(people, 45) / 45.0
            k_t = 0.6
            rh_target = 44.0 + 8.0 * min(people, 45) / 45.0
            k_h = 0.4

        self.temp += (t_target - self.temp) * k_t / 60.0
        self.rh += (rh_target - self.rh) * k_h / 60.0
        self.rh = min(80.0, max(20.0, self.rh))


def minute_of_day(moment: datetime) -> int:
    return moment.hour * 60 + moment.minute
