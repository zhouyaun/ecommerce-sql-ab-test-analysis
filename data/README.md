# Data 数据说明

原始数据不提交到仓库（约 43.5 MB），本地运行 `python src/download_data.py`
（或直接 `python src/analysis.py`，会自动下载）即可生成：

- `data/raw/online_retail_ii.zip` / `data/raw/online_retail_II.xlsx`
  来源：Chen, D. (2012). *Online Retail II* [Dataset].
  UCI Machine Learning Repository. https://doi.org/10.24432/C5CG6D
  许可：Creative Commons Attribution 4.0 International (CC BY 4.0)。
  直接下载：https://archive.ics.uci.edu/static/public/502/online+retail+ii.zip
- `data/retail.db`：由 `src/analysis.py` 本地生成的 SQLite 数据库，不提交。

仓库中只提交 `outputs/` 下的聚合小表（CSV / JSON / SVG），均为上述
CC BY 4.0 数据的派生汇总，引用时请同时注明原数据集出处。
