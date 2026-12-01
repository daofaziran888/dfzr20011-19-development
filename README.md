# 水域生态巡护记录

巡护员、监测员和河长在移动端中记录水域生态巡护路线、水质采样与岸线变化，支持离线工作、断网回传和现场照片归档。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/routers/next_station.py  下一站领办凭据专用接口（含 /api/dispatch 别名）
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   ├── app/services/geo.py      Haversine 距离与定位误差区间
│   ├── app/services/next_station.py  附近检索/保留/原子领取/凭据签到/已办/待做
│   ├── app/services/next_station_scenario.py  两部手机竞领08剧本与断言
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 巡护路线 | `patrol_route` | 路线 | 路线名称、起止点位、巡护频次 |
| 水质采样 | `water_sample` | 采样记录 | 采样点、pH值、溶解氧 |
| 岸线变化 | `bankline` | 岸线记录 | 观测点位、变化类型、变化幅度 |
| 物种观察 | `species` | 物种记录 | 物种名称、个体数量、观察生境 |
| 气象观测 | `weather` | 气象记录 | 观测时间、气温、风速 |
| 现场影像 | `photo` | 影像记录 | 拍摄位置、拍摄时间、图片描述 |
| 污染事件 | `pollution` | 事件记录 | 事件描述、发现位置、污染类型 |
| 监测设备 | `device` | 设备 | 设备编号、设备类型、安装位置 |
| 离线同步 | `offline_sync` | 同步队列 | 同步类型、数据条数、创建时间 |
| 任务派发 | `dispatch` | 任务单 | 任务内容、指派人员、执行时段 |
| 月度简报 | `report` | 简报 | 简报周期、覆盖河段、异常项数 |
| 整改督办 | `rectify` | 整改单 | 整改事项、责任单位、整改期限 |
| 季度评估 | `season_report` | 评估报告 | 评估指标、数据来源、评分结果 |
| 本底调查 | `baseline` | 调查记录 | 调查区域、调查方法、调查人员 |
| 预警阈值 | `warning` | 阈值配置 | 监测指标、预警上限、预警下限 |
| 巡护船艇 | `vehicle` | 船艇记录 | 船艇编号、船艇类型、巡航里程 |
| 协调会议 | `meeting` | 会议记录 | 会议主题、参会单位、决议事项 |
| 界桩标识 | `marker` | 界桩 | 界桩编号、经纬度、设置日期 |

## 下一站领办凭据（任务派发手机页）

任务派发页新增「附近可走路线 · 下一站领办凭据」手机入口：前端路由 `/dispatch/nearby`
（任务派发页顶部绿色入口卡、左侧导航「下一站领办·手机」均可进入），后端领域服务在
`backend/app/services/next_station.py`，剧本与断言在
`backend/app/services/next_station_scenario.py`，接口在
`backend/app/routers/next_station.py`。

业务规则与本需求逐条对应：

- **按当班任务筛附近可走界桩**：剧本班组「淠河A段原班巡护组」（小李 `phone-li`、小陈
  `phone-chen`，值守周值班），路线点含 06/07/08/09/10 站与旧任务「甲点」。
  `GET /api/next-station/nearby` 按上报坐标做 Haversine 距离检索，结果区分
  `claimable`（可领取）与 `reassigned/claimed/held/closed`（只能查看或暂不可领）。
- **距离不伪造精确先后**：定位误差半径 150 米时，每个距离同时返回点估计与误差圆盘
  可信区间 `[max(0,d-accuracy), d+accuracy]`。07 站约 20m（区间 0–170m）与
  10 站约 100m（区间 0–250m）区间重叠，接口与页面都明确给出「先后不可确定」的
  可验证说明（含公式与输入），归属以服务端原子领取顺序为准。
- **标记只是意向**：`POST /api/next-station/marks` 记录每部手机的下一站标记、时间与
  定位回执（剧本中两条回执均迟到 35 秒、误差 150m）；标记不预留、不派单。
- **值守短时保留 ≠ 派给**：`POST /api/next-station/holds` 授予带 TTL 的保留；保留期内
  只有被保留人本人可领，另一部手机的附近结果会显示「08 保留给某人、剩余秒数」并给出
  可改领备选。TTL 到期后由扫描器（读取/领取时）自动 `hold_released` 过时释放回可领池，
  全程不产生领取记录。
- **原子领取签发凭据**：`POST /api/next-station/claims` 在单个 `BEGIN IMMEDIATE`
  写事务内校验并签发 `NX-YYYYMMDD-<站号>-<序号>` 凭据（含 token、班组、领取位置与
  距离区间）。同一站并发/重复领取只有一个赢家；后到者得到 `ALREADY_CLAIMED` 与赢家
  信息及改领引导；已改派的甲点返回 `REASSIGNED`；过关闭时间返回 `CLOSED`；保留给他人
  时返回 `HOLD_ACTIVE`。
- **凭据签到与待做口径**：`POST /api/next-station/checkins` 凭凭据开始巡护路线签到，
  凭据变「已签到」；`GET /api/next-station/todo` 把点位分为待领取/我已领待签到/
  本人已走/班组他人已领/旁班接手/已关闭——本人已走（已签到）与旁班接手（甲点）不计
  本次待做。
- **已办记录可查回**：`GET /api/next-station/records` 持久保存每条凭据的班组与领取
  位置（经纬度、误差半径、距离区间、时间），支持人员/关键字/状态筛选；附近页改半径或
  关键字不影响已办查询，前端「已办记录」页签独立保留。

接口同时在 `/api/dispatch/nearby` 与 `/api/dispatch/next-station/*` 提供任务派发页
别名路由，复用同一服务。

### 两部手机竞领 08 的核验剧本

`POST /api/next-station/scenario/run` 用固定虚拟时钟（2026-12-01 09:00 起）完整执行
并返回 15 个步骤、29 条断言与结论；也可以命令行运行：

```bash
cd backend
.venv/bin/python scripts/run_scenario.py          # 服务层剧本，报告写入 runtime/next_station_scenario_report.json
make scenario                                      # 同上
.venv/bin/python -m unittest tests.test_next_station -v   # 14 个测试（含 8 线程并发竞领）
make test                                          # 全部 30 个后端测试
```

对正在运行的服务做真实双 HTTP 客户端演练（保留 TTL 压缩为 3 秒，真实等待释放）：

```bash
make backend          # 终端 1：启动后端（127.0.0.1:8000）
make scenario-http    # 终端 2：python scripts/run_scenario_http.py，19 项断言
```

剧本的核验结论（全部断言通过）：

1. 小李（手机1）先标记 08（mark seq=1），小陈（手机2）后标记 08（seq=2）；
2. 值守为小李短时保留 08（`HOLD-0001`，09:02:10 授予、240 秒后 09:06:10 到期）；
   小陈在保留期看到 08 不可领；
3. 09:06:40 刷新触发**过时释放**：保留单变 `released/ttl_expired`，08 重回可领池，
   此前无任何领取——保留没有派给任何人；
4. **后标记的小陈先到达，09:07:00 原子领取 08 成功**，手机 `phone-chen` 得到凭据
   `NX-20261201-08-001`，09:07:30 凭凭据签到（`CHECKIN-0001`）；
5. 第一人小李 09:08:00 再领 08 被拒 `ALREADY_CLAIMED`（赢家小陈），接口按其接近 08
   的领取位置算出最近可走备选为 **09**；小李 09:08:20 改领 09 成功，手机 `phone-li`
   得到 `NX-20261201-09-002` 并于 09:08:50 签到；
6. 已办两条均带班组「淠河A段原班巡护组」与 150m 误差领取位置；小李视角 09 属本人已走、
   08 属班组他人已领、甲点属旁班接手，三者均不在本次待做；小陈视角对称；
7. 时钟走过 09:15 的 08 临时关闭时刻后落 `station_closed` 事件，已签发凭据与签到仍有效。

前端核验：`cd frontend && npm run typecheck && npm run build` 通过；`npm run dev` 后
访问 `http://127.0.0.1:5173/dispatch/nearby` 可操作完整手机流程，页内「运行完整演练并出报告」
按钮直接调用 `/api/next-station/scenario/run` 展示同一报告。

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。
