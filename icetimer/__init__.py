"""冰雪市集体验赛计时与复核服务（合成赛道、设备与虚构选手）。

纯 Python 3.11 标准库。各模块：

- intervals   公共时间区间与最窄保守界
- clocks      本地时钟 → 公共时刻的线性换算（保持未知部分）
- legacy      旧光电计时串行协议（跨边界重组、重启重计）
- camera      近端相机分片灰度小图重组
- wearables   速滑脚环提取包与租借台账（交接证明）
- newtimer    新计时台 JSON 行（epoch/boot 作用域）
- cards       旧评审台二进制计时卡
- archive     归档消费端离线核对包
- routes      线路版本、相机配准、可达区域
- segments    分段成绩与精度分级
- scenario    固定前序的两套完整安排
- review      申诉评估（同门线判定、保守界）
- scheduler   补设门架调度（落点前可回撤）
- service     上述一切的装配与查询
- server      自包含 HTTP 部署入口
"""

from .intervals import Iv, conservative_bound
from .clocks import ClockBook
from .legacy import LegacyParser, EdgeEvent, segment_boots
from .camera import FrameAssembler, Datagram
from .cards import ResultCard, RankMode
from .archive import build_bundle, verify_bundle
from .scenario import Preamble, build_plan, compare
from .service import TimingService

__all__ = [
    "Iv", "conservative_bound", "ClockBook",
    "LegacyParser", "EdgeEvent", "segment_boots",
    "FrameAssembler", "Datagram",
    "ResultCard", "RankMode",
    "build_bundle", "verify_bundle",
    "Preamble", "build_plan", "compare",
    "TimingService",
]

__version__ = "0.1.0"
