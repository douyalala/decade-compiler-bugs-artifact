# R1-1 最终实验数据导出

- `llvm_bug_version_results.csv`：每行一个 Dataset-Patch LLVM bug，版本为列；同一 bug 的多个测试已合并。
- `llvm_regression.json`：JSON 数组，仅有 repo、instance_id、regression。regression 沿用 GCC 的 known_to_work、known_to_fail、context_search 字段；版本为字符串列表，空字段用 null，context_search 恒为 null。
- `llvm_version_releases.py`：沿用现有 time_interval_analysis.py 的多行常量及 datetime 映射函数格式。
- `llvm_version_release_dates.json`：同一日期映射的 ISO 日期 JSON 形式。
- `provenance.json`：数据口径、计数、输入输出哈希、大小和校验记录。

按已验证的有效结果聚合：任一有效 fail 则 fail；否则至少一个有效 pass 则 pass；无有效结果则 unsupported。unsupported 包含未适配、执行错误、证据不足、缺少结果与排除版本，不表示每个单元格都实际执行过。未采用旧 raw FAIL 统计。

范围为全部 8,377 个 Dataset-Patch 实例（包含全 unsupported 实例），125 个实验版本标签。18.1.0 标签实为 RC，保留该 CSV 列且全为 unsupported；不加入正式发布日期映射或 known 字段。正式日期映射共124项。Dataset-Full 无测试补丁的其他实例未虚构测试行。

T1 可由 known_to_fail 中最早版本的发布日期取得；这不是精确引入时间，也不要求更早 PASS。结果含报告日期之后才确认失败的实例，后续 T1–T2 分析仍须检查时间顺序。所有文件均小于100,000,000字节，无需分片。

使用：analysis/rq1/compute_lifecycle_full.py 按 instance_id 关联 llvm_regression.json，并使用 common/time_interval_analysis.py 的 LLVM 日期映射。源导出及完整证据位于修订工作区 major-comment-todo/work/R1-1/results/。
