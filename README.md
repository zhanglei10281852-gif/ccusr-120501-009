# 冰雪体验赛的现场计时和复核

这里保存两条虚构训练赛道的计时协议、相机帧、当地许可及独立评审样本。设备只在本地联调使用。

Python 3.11 标准库即可读取现有材料。运行 `python -m unittest discover -s tests -v`。旧端支持 `python compat/legacy_score.py fixtures/old-award.bin`，另一接收端用 `python compat/review_packet.py fixtures/old-round.zip` 读取以前有效的活动资料。
