# 实际计时、脚环及裁判回执

固定旧触发帧 `legacy-gates.bin` 来自训练。`conditional-edges.json` 才对应参考器分派的正式轮，两条来件只在分别发生的条件下记录。各设备时钟线性以 `common-local` 区间换算，精度为区间宽度。`at` 类字段为同一公共相对时刻，结果里的终点区间是绝对时刻，实际选手的分段用时可再与其真实起点相减。

脚环 BLE 的提取包为小端 `<wearable:uint16,boot:uint16,seq:uint16,tick:uint32,x_cm:int16,a_cm_s2:int16,quality:uint8>` 及四字节 CRC32。脚环自身不含人名，`bracelets` 的实戴端回读声明具体参赛者、归还和新开启，不可把上个租借期的缓存归到同名脚环的新使用者。映射到门架前需与当前线路、实际许可触发交叉核验。可把脚环知道的横向位置在实测覆盖内投向图像，缺证仍为空白。

新计时台的 JSON 行自终端真实上报。`command_set` 是已收到，`armed` 是现场触发板实际生效，`beam-crossing` 是独立硬件看到通过，`disarmed` 是关闭完成。不同 epoch/boot 不回写旧组。`review-current.zip` 是外站已认证过的赛次48局部归档，`old-round.zip` 对应历史23；只有资料里备案的申请才可再从归档回到新一轮现场补证。
