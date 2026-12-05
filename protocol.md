# 沿触发器、裁判和近端影像

旧光电计时读头以串行字节流输出小端记录，头 `0x85AD:uint16, detector:uint8, boot:uint8, seq:uint16, millisecond:uint32, input:uint8, edge:uint8`，末尾为覆盖头的 CRC32。沿 1 为遮挡、0 为恢复；侧翼输入的实体门位置在 `lanes.json`。相机通过近端 UDP 发送网络字节序 `<camera:uint16,boot:uint16,frame:uint32,tick:uint32,part:uint16,total:uint16>` 后跟 16×12 8 位灰度图的连续字节。片段顺序非保证。新触发器以一行一份 JSON 上报，本机实际 arm/ready/edge/disarm 各有回执和采样顺序。公共时钟从本地和实际共同采样区间确定，请保持未知部分。旧光电开关 `STAGE`/`RELEASE` 是串行命令，状态回应不当作过线。新设备有队列，并分别报 receives、activated、captured 与 disarmed。

`moves.json` 是旧线与后移线的本地坐标配准和现场实际采用。赛道移动时先从固定参考点重新建立正交位置，未知的横向跨度不可按照片宽度补全。`schedule.json` 列日期为合成活动日的相对整数毫秒、组别和接待时间。未发任何出口之前，报名端可以保持已有的低精度出发条件和一项完整精度承诺。`conditional-captures.json` 描述同一活动两个可单独选择的原始后续来件。

旧评审台的结果卡是小端 `<0xC15B:uint16,start_generation:uint16,run_id:uint32,split_from_ms:uint32,split_through_ms:uint32,frame_id:uint32,rank_mode:uint8>`，后为 CRC32。rank_mode 0 为只知区间，1 为可进行精度复核，2 为只保有已发生事实。归档消费端接受 `review.json` 目录，其中 objects 是文件名至 SHA-256；随后可回送形如 `review-return.json` 的实地局部请求。`old-award.bin` 和 `old-round.zip` 是另一天旧评审的兼容输入。
