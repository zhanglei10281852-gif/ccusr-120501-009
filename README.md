# 冰雪体验赛的现场计时和复核

这里保存两条虚构训练赛道的计时协议、相机帧、当地许可及独立评审样本，
以及一套可自行部署的 Python 计时与复核服务 `icetimer/`。赛道、设备与
选手全部为合成数据，只在本地联调使用，不接正式比赛。

## 环境要求

- Python 3.11+，仅标准库，无需安装任何依赖。

## 启动说明

```bash
# 1) 跑全部联调测试（可重复运行）
python -m unittest discover -s tests -v

# 2) 命令行总览：入库汇总、两套安排、分段、申诉、run 59 计时卡
python -m icetimer --fixtures fixtures summary
python -m icetimer --fixtures fixtures plan --choice when_reference_north
python -m icetimer --fixtures fixtures plan --choice when_reference_south
python -m icetimer --fixtures fixtures segment 48
python -m icetimer --fixtures fixtures appeal
python -m icetimer --fixtures fixtures card59

# 3) 启动 HTTP 服务（默认 127.0.0.1:8073）
python -m icetimer.server --fixtures fixtures --port 8073
```

HTTP 端点（全部 JSON）：

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/health` | 存活检查 |
| GET | `/query/warmups` | 热身经过 |
| GET | `/query/starts` | 正式出发 |
| GET | `/query/crossings` | 实际过线 |
| GET | `/query/frames` | 看台收到图（齐缺与迟来标记） |
| GET | `/query/rankings` | 决赛排名 / 无官方名次参与记录 / 待独立取证 |
| GET | `/segments/<run>` | 某条次的分段结果 |
| POST | `/ingest/late-fragment` | 补录迟来分片（十六进制数据报） |
| POST | `/appeals` | 办理固定前序里的申诉并返回评估 |

## 两个旧消费端

```bash
python compat/legacy_score.py fixtures/old-award.bin   # 旧评审台读二进制计时卡
python compat/review_packet.py fixtures/old-round.zip  # 归档消费端核对离线包
```

服务产出的 run 59 计时卡（`card59`，与 `fixtures/next-race-59.bin` 逐字节
一致）和归档包（与 `next-race-59.zip` 同目录同摘要）同样可被这两个旧端
读取；局部改版提交后两端各自重新核对，旧卡在对方真正领到新版前保持可读。

## 目录

- `icetimer/` — 服务包：协议（`legacy`/`camera`/`wearables`/`newtimer`）、
  时钟换算（`clocks`）、分段（`segments`）、固定前序两套安排（`scenario`）、
  申诉评估（`review`）、补设门架调度（`scheduler`）、装配（`service`）、
  HTTP 部署（`server`）。
- `fixtures/` — 合成来件：串行沿、相机分片、脚环提取包、线路与配准、
  调度与承诺、复议来件、下一轮产物。
- `compat/` — 两个旧消费端脚本。
- `tests/` — 联调测试（`python -m unittest discover -s tests`）。

## 规则摘要（测试逐项锁定）

- 旧光电串行流跨读取边界重组；重启（boot 更替）后 seq 从零重计，同一
  输入在新 boot 下换含义；`STAGE`/`RELEASE` 状态回应不当作过线。
- 相机分片乱序重组为 16×12 PGM；迟来分片保留经手人与领取时刻，补齐后
  只进原成绩的独立复议，不改写原成绩。
- 各设备时钟按锚点线性换算到公共时刻，精度为区间宽度；无锚点或锚点
  矛盾的部分保持未知。分段 = 终点区间 − 起点区间，宽度即误差上界。
- 有效分段由当时有效线路（半开时间段）、参赛条次与共同时间范围决定；
  光电与帧指示不只凭抵达先后配对；同一来源键的证据不得复制成另一轮
  抵达。新计时台事件按 epoch/boot 限界，不回写旧组。
- 固定前序：参考记录装置一次只能走一个方向。两套安排都满足两组最低
  结果加一份完成精度，但发令窗口、完整证据归属与见证时点不同。
- 补测期两端只有部分文件时，不先报正式计时收件，也不阻塞另一站本可
  开的通道。
- 申诉：屏幕圈选区域按当时镜头配准投回线路；补设门界只认候选动作后
  回读的落点与当前 epoch；缺证仍为空白，不把部分缺失的时间轨推算成
  完整穿越；凑不齐完整时序的斜穿不作可证违规。冲突时为旧裁判输出
  最窄保守时间界，为新复议端给出光电、脚环与真实通过时机的全部依据。
- 脚环换租借人未归零时，旧缓存按 (wearable, boot) 与租借窗口归属；
  新选手记录开启前须登记机认领加起点设备回读证明交接。
- 撤下场点只撤未来领取；独立站已读、确实重新发布与原始出发证据分别
  保留。归档包只在 rights 指定的站可读。
