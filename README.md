# 同样的天气，空气一样脏吗？——2021–2025 年中国 36 城污染与气象条件的关系

> 数据可视化大作业仓库（成员 A：数据与分析引擎已完成三阶段全部交付，成员 B、C 可直接基于数据契约与样例数据并行开发）

## 目录结构

```text
├── data/
│   ├── meta.json             # 城市(经纬度)、6区域与固定色相、AQI六级色板、分箱边界、阈值、1826日期表
│   ├── data.json             # 列式主表（65,736 行 = 36 城 × 1,826 天，按 dateIdx × cityId 排序）
│   ├── derived.json          # 列式派生字段 + 区域×月份汇总 + 情景矩阵概率表 + 首要污染物构成表
│   ├── analysis.json         # V5 气象标准化、V10 不利气象日哑铃、V11 污染过程、V12 敏感度、V13 孪生日
│   ├── audit_report.json     # 数据清洗与质量核查结构化报告
│   └── sample/               # 样例数据（3城 × 1年 = 1,095行，字段与全量100%一致，供 B/C 第1天开工）
├── lib/
│   └── d3.v7.min.js          # 本地离线 D3 v7（不依赖 CDN）
├── modules/
│   ├── store_mock.js         # 成员 A 联调用模拟 store（含 Uint8Array 掩码工具，合并时可替换为成员 C 正式 store）
│   ├── weatherNorm/index.js  # V5：气象标准化年际对比（SVG，含 Bootstrap 95% 置信带）
│   ├── dumbbell/index.js     # V10：区域哑铃图（不利气象日 2021 vs 2025，点击联动区域）
│   ├── pollutantStream/index.js # V9：区域×月份首要污染物构成流图（平滑过渡）
│   └── twinDays/index.js     # V13：“孪生日”对比（2021 vs 2025 最相似天气日配对）
├── scripts/
│   ├── 01_build_contract_data.py  # 原始 CSV 清洗核查 + 生成契约文件与样例数据
│   └── 02_run_analysis_models.py  # 气象标准化模型（时间块 CV + Bootstrap）、V10–V13 分析计算
├── docs/
│   ├── DATA_CONTRACT.md           # 数据契约与模块接口规范（给 B、C 对接）
│   ├── DATA_AUDIT_REPORT.md       # 数据清洗与质量核查报告
│   └── MEMBER_A_PROJECT_DOC.md    # 项目文档（成员 A 负责章节）
└── demo_member_a.html             # 成员 A 独立联调演示页（离线运行 V5/V10/V9/V13 四图联动）
```

## 快速本地预览（离线可运行）

在仓库根目录启动本地静态服务：

```bash
python -m http.server 8000
```

随后在浏览器打开 `http://localhost:8000/demo_member_a.html` 即可交互查看 V5、V10、V9、V13 四图联动及 PM2.5 / O₃ 切换。
