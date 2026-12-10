# OPEN_FINDINGS: 生产接口审计问题登记表 (Master Registry)

## 2026-12-10 — 反向反馈闭环专项审计

### 1. 当前研究状态

FEEDBACK CHAIN AUDIT
CF PAUSED
IMPLEMENTATION NOT AUTHORIZED

原有五大数学问题及其研究成果全部保留。

第三项数学问题中的以下机制继续保留：

- 全局动态约束及跨帧独立余量管理。
- EMD 局部异常运动等效恢复。
- SO(3) 旋转对数映射。
- 向量正交分解。
- SVD 奇异值分解。
- VB 双向弹性缓冲。
- 已有 Root BOX 研究成果。
- 已有全身非线性恢复能力及容量标定成果。

不撤销已经取得的数学研究证据。

当前暂停 CF 系列：

CF-1：求解候选恢复及空方向退出修复。
CF-2：跨帧热启动与有限旋转预测。
CF-3：重复计算消除及性能优化。
CF-4：连续帧稳定性验证。
CF-5：连续跑酷长序列验证。

暂停原因：

继续针对单个失败候选、单个数值请求或特定失败帧
增加局部修复，无法替代完整反馈链的一致性。

现阶段研究重点转向全身运动反向反馈闭环。

不将 CF 系列登记为失败或废弃。
不删除其已有实现、数学研究及实验结果。

### 2. CF-1 最新实验记录

实验源码基线：

dd9a2e54db34d74a7bd39df993cbdb5250a55f4e

本地证据：

Third-Joint-VB-CF-REC-results.zip

运行时间约 847.63 秒。
进程退出码 0。
实验状态 TIME_BUDGET_PARTIAL。

VB 实验组成功提交前三帧。
第四帧未成功提交。
无 VB 对照组未完成。

第121号数值请求的恢复修复已被实际联合求解采用。
后续第129号数值请求再次发生候选恢复阻塞。

现有证据支持候选恢复修复具有实际作用，
但尚不足以证明长期连续运动稳定性。

本地实验原始 ZIP 尚未作为仓库内证据提交。
不得将本次实验登记为完整通过。

### 3. 负责人关于 EMD 与 VB 的正式裁决

EMD 与 VB 执行相同的局部余量管理原则。

未经实际采用的候选或恢复建议，
不得导致对应余量消耗、调整、覆盖或历史状态变化。

候选被拒绝时，
必须恢复该候选尝试之前的原有局部状态及余量。

不得因单个候选被拒绝，
撤销此前已经合法接受的其他搜索进展。

必须严格区分：

- 建议生成。
- 建议送达。
- 求解方向变化。
- 对应建议实际采用。
- 有限构型候选接受。
- 真实物理帧提交。

上述事件不具有等价关系。

仅送达建议或产生不同搜索方向，
不足以证明对应 EMD/VB 建议已被实际采用。

合法采用所形成的候选状态仍为暂态状态。
真实历史状态仅随合法物理帧提交而发布。

整帧失败时不得提交候选余量状态。
候选拒绝不得额外推进物理时间。
正常回弹继续遵循已有数学定义及真实时间语义。

具体采用归因、暂态状态合并及反馈接口，
留待后续专项审计和负责人裁决。

EMD 与 VB 仅负责各自局部职责。

两者均不拥有：

- 全身运动统领权。
- 人体运动指令权。
- 独立姿态决策权。
- 骨骼直接写入权。
- 跨部位余量调配权。
- Root/Pelvis 控制权。
- 上游运动意图修改权。

Root/Pelvis 继续由全身协调器统一负责。

EMD 与 VB 不得修改硬约束、原有物理容差、
人体解剖限制及其他部位的合法余量。

### 4. 反向反馈链审计发现

以下编号仅作为审计问题索引，
不构成实施任务编号或代码修改授权。

FB-F01：运动规划层失败传播分层不足。

现有 MotionPlanner 能够接收动作最终结果，
但候选失败、意图不可行与动作整体失败之间，
尚缺少完整的分层反馈合同。

不得因此让 MotionPlanner 接管底层数学迭代。

FB-F02：时间及动作进度反馈。

当前固定动作时序与实际人体运动进度之间，
缺少完整的重新协调机制。

必须区分物理时间、动作阶段、意图时间及求解迭代。

不授权直接修改原有物理时间合同。

FB-F03：实际人体状态与后续运动意图之间的反馈不足。

已核对五类正式 MotionAction：

StartStopWalkAction
SprintStartAction
RunAction
SprintBrakeAction
TerrainWalkAction

实际执行反馈主要用于状态记录、结果验证及动作衔接，
尚未充分参与动作内部后续运动意图生成。

TerrainWalkAction 中 current_motion_state 存在初始化与更新，
但未作为后续运动意图生成的实际输入。

FB-F04：独立上肢意图反馈不足。

上肢运动段主要依据时间选择并计算目标。
不可达意图与后续目标生成之间的反馈关系待审。

FB-F05：接触失效反馈消费不足。

已有接触刷新、实际几何验证及失效接触过滤机制。

尚需审查接触失效信息如何被相应上游职责主体消费。

保留接触模型及环境事实的原有权威性。

FB-F06：接触状态身份与反馈边界。

必须区分接触意图、环境可行性、实际接触及物理受力。

该项属于职责和反馈合同审计，
不直接认定为代码缺陷。

FB-F07：动力学可行性反馈未被充分消费。

现有动力学能够区分控制目标满足、
控制不可行但合法物理推进、数值失败及物理拒绝。

应审查这些信息与上游运动意图之间的反馈消费关系。

不得替换原有 Newton–Euler 物理标准。

FB-F08：Bridge 同帧反馈流转不足。

当前参考构型、动力学预测和实际全身协调依次执行。

同一逻辑帧内的拒绝信息回传与重新协调关系尚不完整。

Bridge 不得因此取得人体运动决策权。

FB-F09：成功反馈与失败反馈不对称。

BridgeExecutionResult 已具有丰富的成功执行信息。

求解异常及失败结果缺少完整的结构化反馈消费合同。

不得通过吞没异常掩盖实际失败。

FB-F10：数值候选生命周期不完整。

数值后端存在多个内部候选，
但对协调器主要交付单一搜索方向。

有限构型拒绝、其他候选保留、
失败信息回传及重新选择之间缺少完整闭环。

FB-F11：恢复候选接受语义不一致。

部分 CF 沙盒替代恢复路径与原有恢复路径，
对尚未完全进入硬约束可行域的恢复候选，
使用不同接受条件。

应审查统一恢复语义，不得放宽硬约束。

FB-F12：数学搜索回退与物理状态回滚。

当前帧内部已接受搜索构型，
不得与已经提交的实际物理状态混淆。

数学候选恢复归全身协调器。
真实状态完整性归现有事务体系。

禁止新增竞争性事务体系及运动恢复状态机。

FB-F13：EMD/VB 未采用候选余量问题。

CF-1 沙盒存在以消息送达作为 VB 容量需求登记依据的行为。

该行为与负责人最新裁决冲突。

EMD 与 VB 均必须遵守未采用即恢复原有余量的原则。

该项登记为实验实现语义问题，
不认定为 EMD/VB 核心数学失败。

FB-F14：EMD/VB 局部恢复效果反馈不足。

局部建议的采用、拒绝、约束冲突、
剩余异常及恢复结果之间的反馈关系尚不完整。

不得扩大 EMD/VB 原有控制权。

FB-F15：研究样本与实际运动状态身份混合风险。

必须区分研究性异常样本、未接受数值候选、
已接受搜索构型及实际提交人体状态。

研究性异常不得自动作为实际人体运动事实。

FB-F16：真实执行失败后的反馈关系。

已有 WBC 验证、实际采样及事务回滚机制。

尚需审查在确认安全回滚后，
可恢复的运动问题如何返回全身协调器。

不得重新设计现有事务体系，
不得让 WBC 或 IK/FK 自行决定人体运动。

### 5. 当前审计结论与实施边界

现有系统已经具备：

- 统一正向人体运动执行链。
- 真实物理状态跨帧反馈。
- 实际人体测量。
- 接触验证。
- 唯一逻辑帧提交。
- 原有事务授权、隔离与回滚。
- 动画输出与人体控制权隔离。

当前重点审计：

- 反馈信息生产者。
- 反馈信息消费者。
- 反馈信息身份及时间语义。
- 各层反馈职责。
- 各层运动决策权限。
- 候选拒绝与恢复关系。
- 上游运动意图可行性反馈。
- EMD/VB 局部状态及余量生命周期。

上述16项为审计发现，
不等同于16个已经确认的代码 BUG，
不构成16项代码修改授权。

当前已覆盖五类正式动作、独立上肢意图及主要执行链。
历史原型和外部调用者尚未穷尽。

后续按照真实上下游依赖，
从运动规划层向下逐项审定。

禁止无差别重构。
禁止继续堆叠 CF 局部补丁。
禁止擅自新增模块、函数、数学公式、门禁及测试。
禁止修改原有硬约束及控制权。
禁止提前实施未经负责人裁决的反馈架构。

第三项数学联合验证尚未完成。
FULL 完整通路验证尚未完成。
连续跑酷长序列及实际动画验收尚未完成。
当前不具备生产准入结论。

> 2026-12-04 当前唯一准入状态：
>
> 全身统一架构收敛七项及Bridge拆分已完成源码实施和独立静态审查。
>
> 人体完整执行链通用一致性验证：
> FIX-1及FIX-2-1至FIX-2-4已完成联合快速运行验证。
>
> QUICK-2：8/8 PASS，25/25帧成功提交，退出码0。
> Blender 5.1.1，Build Hash b70da489d7f4。
> 冻结生产源码：3aeeaa79cb9d5b674ac2805dad4f11887c506abd。
> 验收证据提交：644a32f48bf5480e189438147d48324d16aa8ce0。
> 完整日志提交：ca4393786846d4beefb278fe1f3e87c80d2636c1。
> 证据目录：docs/evidence/full_human_execution_chain/quick-2/。
> QUICK-1与QUICK-2测试输入及验收容差完全一致。
>
> 项目负责人批准将上述阶段性成果收归master。
> 实际主干状态以Git引用核验为准。
> 本次归并不代表7D-5全量验收完成。
>
> FULL完整通路验证及实际动画验收尚未完成。
> 现有生产源码冻结，不授权进一步直接修改。
> 后续数学优化仅允许在独立沙盒中开展A/B对照实验。
> 实验结论经独立审计及负责人批准后，才允许进入生产代码修改。
>

> 2026-12-02 历史准入状态记录：
>
> 当前工作属于7D-4与7D-5之间的独立全身统一架构收敛模块。
> 7D-5继续保持FROZEN。
>
> 冻结分支：task/7d-5。
> 冻结 HEAD：9b2fb1494c1aa600d7a75220926f9becb047d133。
>
> 第一项（初始化与连续帧统一求解生命周期）：STATICALLY REVIEWED — OWNER ACCEPTED。
> 接受基线：c8c62b5207457f8251fdc397c64ebd6d91e403e1。
>
> 第二项（Bridge 多重生产路径及控制权收敛）：STATICALLY REVIEWED — OWNER ACCEPTED。
> 接受基线：985be6afb3d037def27df8cde82c92091e7c567c。
> 全身构型坐标由骨架拓扑、JointModel、浮动基座和骨盆定义。删除按原生执行分类裁剪构型坐标及在执行入口重复生成 IK 初值的逻辑。直接关节命令、末端命令及原生 IK 初值来自同一最终候选，经过唯一 WBC 执行入口。
> 手部位置意图通过 PlannedHandTarget.world_xyz 表达。None 保留原生执行请求且省略位置残差，世界原点可作为真实目标。八处历史占位仅同步该坐标字段。
> 四肢接触在协调前解析。新接触与持续接触共用当前环境查询和几何确认。持续接触按已提交锚点查询，确认表面身份及 1e-5 米锚点一致性后保留接触身份、局部接触点和固定世界锚点。环境失效沿 ARTICULATED_LOCK_CONFLICT 传播，已解除接触移出本帧构型约束。执行后以实际骨骼变换和本帧确认的环境几何验证，再提交状态。
> 保留连续实际执行模式与请求或已提交配置不一致的熔断，并拒绝未建模的混合影响。有限构型编码与解码、未定义的接触方向合同及区间接触力转换仍按后续节点边界处理。
> 第三项（人体解剖约束及多重标准统一）已完成范围审计，负责人批准划分为十个子节点。3-1 为 STATICALLY REVIEWED — OWNER ACCEPTED，接受基线 b1423e644a6f34a84c543b5e5942cca2390d260a。3-2 为 STATICALLY REVIEWED — OWNER ACCEPTED，接受基线 9493e447305770171e293dcae9b71cbcb7160c51。3-3 为 STATICALLY REVIEWED — OWNER ACCEPTED，接受基线 d7bb35fcb9b1adc3eaf6d13996f7fca5bdd4ffc4。3-4 为 STATICALLY REVIEWED — OWNER ACCEPTED，接受基线 ef03474471d9842d1104f5be36372a3dfa71e245。3-5 为 STATICALLY REVIEWED — OWNER ACCEPTED，接受基线 460f44d09eb88a6d56a7d353a2406698aa71d4df。3-6 为 STATICALLY REVIEWED — OWNER ACCEPTED，接受基线 9b2fb1494c1aa600d7a75220926f9becb047d133。3-7 为 STATICALLY REVIEWED — OWNER ACCEPTED，接受基线 54b4f245d8f1a658ed889a468edadc07b0304a53。3-8 为 STATICALLY REVIEWED — OWNER ACCEPTED，接受基线 93ce9c0251c16863c52d8f1ff8062c4c1d34e0c7。3-9 为 STATICALLY REVIEWED — OWNER ACCEPTED，接受基线 7c56bdc2c4795b0ee3c84b4e0780bb309c58658a。3-10 为 STATICALLY REVIEWED — OWNER ACCEPTED，接受基线 a31ea883a0db3de970d77b5216cd08a6291643b8。第三项十个子节点全部完成源码实施及独立静态审查，第三项整体状态为 STATICALLY REVIEWED — OWNER ACCEPTED，统一测试及运行验收尚未执行。
> 双膝 shin.L、shin.R 的局部 X 为 [-145°, 0°]，双肘 forearm.L、forearm.R 为 [0°, 145°]。Leg IK 从默认 JointModel 读取膝关节上下界，Arm IK 通过 wiring 向 Layer 4 传入同一默认模型并读取肘关节上下界。
> 删除原生膝肘独立数值及 Bridge 的膝关节正 X 附加限制。Bridge 使用解剖范围与实测执行器范围的交集进行初始化投影和候选验证。完整自定义 JointModel 的跨模块传递仍归 3-9。
> 3-3 统一从实际 Armature 静止两骨几何和 JointModel X 轴上下界计算四肢径向可达区间。有原生 X 限制时先取交集。以合法区间中绝对角度最远、最近的点代入 d(θ) = hypot(a − b, 2√(ab) cos(θ/2))，分别得到最小、最大距离。
> Leg IK、Arm IK 的 Layer 4 几何预处理、足部支撑反馈、WBC 四肢反馈和 Bridge 既有腿部初值共用该计算。运行时脚踝、腕部世界距离与按世界尺度换算的静止骨长一致。Bridge 使用静止父级矩阵的连杆长度和既有刚体尺度合同。
> 支撑近边界诊断使用派生最大距离加原有 0.015 米漂移容差，几何域仍由两骨与关节范围决定。固定距离常量保留供历史接口兼容。默认骨架理论区间为下肢约 [0.2473, 0.8200] 米，上肢约 [0.1727, 0.5600] 米。这些数值是数学推导参考。
> 3-4 以 JointLimitSpec.allowed_dofs 定义独立解剖轴。constraint_mode 描述约束类型，原生轴锁描述执行能力。双肘保留 X、Y，Z 名义上下界为零。双膝保留 X，Y、Z 名义上下界为零。
> 非独立轴的名义上下界均为零时，验证使用现有 2.0° 实测偏差松弛。任一上下界非零时，还保留原有上下界检查。相同规范值产生相同验证结果。数学投影按 allowed_dofs 将非独立轴归零，实际采样角度仍原样进入验证。
> 3-5 将现有 ROM 数值精度统一定义于 joint_limits.py。ROM_CANDIDATE_TOLERANCE_RAD 为 1e-7 弧度，ROM_MEASUREMENT_TOLERANCE_DEG 为 0.01 度，ROM_NONINDEPENDENT_MEASUREMENT_SLACK_DEG 为 2.0 度。
> Bridge 迭代候选的原始 Euler 坐标边界检查使用统一候选精度，迭代候选与最终候选的 ROM 验证均通过 math.degrees 转换并显式传递该精度。WBC 对实际求解构型显式使用普通测量精度，非独立轴保留既有测量松弛。候选与实际构型共用人体解剖定义，测量松弛不构成新增解剖自由度。
> 解剖上下界、原生执行域交集、可达性、接触、末端跟踪、动力学及其他求解精度保持不变。3-5 已通过独立静态审查并获负责人接受，未执行测试、Blender 或数学实验。
> 3-6 将复合旋转度量收归 JointLimitSpec 的共享私有数学方法，ROM 验证与数学投影共用同一度量及有效复合上界。
> 椭圆约束根据 X、Z 坐标符号分别选取对应方向的解剖半轴，同时保留独立轴上下界和既有复合角度上限。Y 轴保持现有独立旋转语义。非椭圆复合约束使用单位四元数的最短有限旋转角。
> 数学投影保持独立轴范围及非独立轴名义构型。默认椭圆关节保留解析径向收缩，其他既有复合投影复用区间二分。非零下界不得被复合投影突破，无法构造合法投影时如实报告，不宣称全局合法域为空。
> 复合违规反馈使用实际方向对应的有效上界。现有解剖参数、数值精度、骨骼变换和生产写入权保持不变。3-6 已通过独立静态审查并获负责人接受，未执行测试、Blender 或数学实验。
> 3-7 在 JointLimitSpec 现有构造合同中统一检查关节标识、独立轴序列、约束类型、角度数据维度、有限性、上下界及复合参数。合法轴序列和角度数据固化为元组，弧度缓存从已验证的角度数据生成。
> 关节角度区间遵循现有主值坐标域，保留完整周期兼容表达、合法非零下界及零宽度范围。非独立轴必须能够表达零名义构型，历史合法非零边界的验证语义保持不变。
> preferred_deg 必须为满足独立轴范围、非独立轴名义值及既有复合约束的合法参考构型。复合检查复用 3-6 的数学度量，不引入另一套人体合法域或投影算法。
> ROM 验证与数学投影在归一化前拒绝非有限及非法数值输入，验证容差保持有限且非负。现有解剖参数、数值精度及投影算法保持不变。3-7 已通过独立静态审查并获负责人接受，未执行测试、Blender 或数学实验。
> 3-8 收敛 JointModel 的人体骨骼覆盖、关节身份一致性、重复定义处理及实际骨骼缺失反馈。标准人体解剖关节集合复用既有骨架定义，root 与 pelvis 保持非解剖约束基座语义，部分关节旋转验证接口保持不变。
> 未知关节及缺失规范不得静默解释为合法的无约束关节。非独立自由度违规纳入既有数值违规反馈及最大违规量统计，保留原有测量松弛量和解剖参数。
> 3-8 已通过独立静态审查并获负责人接受，未执行测试、Blender 或数学实验。
> 3-9 以 WholeBodyController 持有的 JointModel 作为当前生产执行链的人体解剖模型引用，将同一模型传递至原生 Leg IK、Arm IK、Layer 4 自动初始化、四肢可达性计算及足底支撑反馈。
> Bridge 的全身协调、实际构型采样、Tracker 与接触查询使用同一权威模型。独立调用入口保留未显式提供模型时的默认模型兼容行为。现有人体参数、执行器能力、数学算法及姿态写入权限保持不变。
> 3-9 已通过独立静态审查并获负责人接受，未执行测试、Blender 或数学实验。
> 3-10 收敛 ROM 数学投影与生产姿态写入权。JointModel.clamp_armature_pose 仅返回数学投影候选及修改量，不写入骨骼或刷新依赖图。历史 apply 和 update_scene 参数保留为兼容输入，不再授权姿态写入。
> WBC 删除执行后 ROM 截断及仅服务于该截断的冲突反馈路径，保留实际 ROM 违规、末端追踪、可达性及 CoM 反馈。历史 enforce_rom_clamping 参数保留为兼容输入。Bridge 现有统一协调执行路径保持不变。
> 历史直接 ROM 写入测试合同留待统一测试审计阶段处理，本轮不修改测试或历史证据。
> 3-10 已通过独立静态审查并获负责人接受，未执行测试、Blender 或数学实验。
> 第四项（动作模块及执行器生命周期收敛）五个子节点全部完成源码实施及独立静态审查，整体状态为 STATICALLY REVIEWED — OWNER ACCEPTED。统一测试及运行验收尚未执行。
> 第四项以现有 MotionPlanner、MotionRuntimeContext、MotionAction、KinematicBridgeExecutor、WholeBodyController 及原生 IK/FK 执行链为基础，收敛执行器创建、序列初始化、历史动作入口、连续动作衔接、结束及动画资源生命周期。
> 第四项不重新实现已有动作数学，不修改步态公式、人体解剖参数、全身协调数学、接触物理及动力学模型，不新增控制器或第二条生产执行路径。
> 五种正式动作已经接入 Bridge 统一执行链，4-1 删除动作内部独立创建执行器的备用路径，4-2 收敛正式序列初始化职责，4-3 将三个历史步行生成器接入同一序列初始化合同。
> 第四项范围审计已覆盖主要生产动作及执行器调用链，尚未穷尽全部外部场景入口及自定义 MotionAction 实现。未确认实际生产调用的接口不直接登记为已证实的生产缺陷。
> 4-1 为 STATICALLY REVIEWED — OWNER ACCEPTED，接受基线 37da323d74abecd4b1adc2734285a75d55baaa38。4-2 为 STATICALLY REVIEWED — OWNER ACCEPTED，接受基线 618a0b0bdcd8552e4b1e5f888c3354302c2722cd。4-3 为 STATICALLY REVIEWED — OWNER ACCEPTED，接受基线 6bf23302f8c2ff69d631b58f60fb0c3a23bdcf33。4-4 为 STATICALLY REVIEWED — OWNER ACCEPTED，接受基线 7582f769e6a986dd917fd7d8ab289c8bc150ecd1。4-5 为 STATICALLY REVIEWED — OWNER ACCEPTED，接受基线 afe50e0bb3387717612569d8d6bacd1b5024f918。
> 4-1 保留 MotionPlanner 现有共享执行器创建入口及 MotionRuntimeContext 的传递合同，删除五种正式动作内部的备用执行器创建逻辑。实际动作执行直接绑定上游提供的 execute_frame 接口，不创建或替换执行器。纯数据规划保留无执行器的上下文兼容能力。
> 4-1 不改变序列初始化、历史生成器、连续动作衔接、动画资源生命周期或现有动作数学。
> 历史无执行器直接运行动作的测试合同留待统一测试审计阶段处理。
> 4-1 已通过独立静态审查并获负责人接受，未执行测试、Blender 或数学实验。
> 4-2 将正式 MotionPlanner 新序列的初始 Root 与骨架写入收归现有 WBC 构造入口。MotionPlanner 解析初始状态数据，经 Bridge 的 sequence_initial_state 可选输入传递至 WBC，不新增持久状态或初始化管理器。
> WBC 在现有资源准入后初始化 Root 和骨架，使用同一权威 JointModel 配置 Leg IK 与 Arm IK。删除 MotionPlanner 中重复的 Leg IK 配置及初始化后的重复 Leg IK 复位。新序列复用既有双臂事务复位入口，避免沿用旧序列 Arm IK 权重。
> 既有前置动画清理调用收敛为一次，原有上肢动画清理、动画资源所有权及持久化逻辑保持不变。历史生成器、显式重置接口、连续动作衔接及首帧数学求解保持不变。动画曲线与控制器最终初始化一致性留待 4-5 处理。
> 4-2 已通过独立静态审查并获负责人接受，未执行测试、Blender 或数学实验。
> 4-3 保留三个历史步行生成器的合法独立序列入口、公开函数签名、动作数学、帧数量及返回数据合同。三个生成器使用现有 create_initial_motion_state 构造初始状态，经 sequence_initial_state 输入复用 Bridge 与 WBC 的统一序列初始化链。
> 删除三个历史生成器内部的 reset_pose、setup_leg_ik 和 reset_leg_ik 重复初始化调用。每个独立序列仅创建一个 Bridge，逐帧执行仍沿原有统一执行入口。
> 三个历史生成器的六处足部实际反馈读取显式使用当前执行器的权威 JointModel，不修改反馈结构或可达性数学。原地行走的额外循环闭合帧及历史返回记录范围保持不变。
> 保留原有前置动画清理接口及调用方，不复制上肢动画清理代码，不修改历史原型、场景入口、连续动作衔接及动画资源生命周期。历史动作数学与当前协调合同的运行兼容性留待统一测试审计。
> 4-3 已通过独立静态审查并获负责人接受，未执行测试、Blender 或数学实验。
> 4-4 将 MotionPlanner 中上一动作结束状态与下一动作入口调度数据分离。下一动作入口继承既有状态，仅沿原有时间公式调整目标起始帧号及时间，不将该调度数据登记为新的实际测量或提交状态。
> 通过全部既有结果合同检查后，统一使用最后一个轨迹状态作为 ActionExecutionResult.final_state、后续动作状态来源及正常序列最终状态。不新增检查门禁，不重新计算人体状态。
> 同一序列继续复用现有 Bridge、WBC、Tracker 及 MotionRuntimeContext。动作衔接与正常序列结束不执行初始化或重置，不自动改变实际姿态、速度、接触及跨帧历史。
> 明确 Bridge.reset 仅清除序列历史，WBC.reset_all_controls 仅执行显式控制器复位。两者现有函数体及恢复合同保持不变，历史重置不得解除既有重新初始化要求。
> 4-4 不修改动作数学、首帧求解、初始化实现、逻辑帧提交边界及动画资源生命周期。
> 4-4 已通过独立静态审查并获负责人接受，未执行测试、Blender 或数学实验。
> 4-5 将四个正式及历史序列入口的既有动画清理职责收归 WBC 新序列初始化，通过现有资源准入后、实际人体初始化前统一调用既有动画清理函数。动作调度及历史生成器不再直接清理动画。
> 统一动画清理覆盖当前 Root、Armature 及已绑定的上下肢控制器，依据原生 IK 约束绑定及 Blender 对象身份收集控制器并去重。保留现有上肢排他所有权核验及完整绑定核验，不清理未绑定的同名控制器，不新增资源管理器。
> Bridge 关键帧持久化使用当前骨架的实际控制器绑定，骨骼及上下肢控制器按实际旋转模式选择动画通道。保留 Root 旋转编码合同、实际约束影响权重、Action Slot、Channelbag、既有 CONSTANT 插值及关键帧返回值核验。
> 4-5 不修改人体运动数学、原生 IK 资源创建机制、动作衔接、显式重置、帧调度及既有逻辑帧提交边界。下肢异常资源排他所有权不由本轮新增机制处理，关键帧完整事务回滚归第六项。
> 4-5 已通过独立静态审查并获负责人接受，未执行测试、Blender 或数学实验。第四项五个节点全部完成源码实施及独立静态审查，整体状态为 STATICALLY REVIEWED — OWNER ACCEPTED。异常下肢资源排他所有权仍受既有原生资源机制限制，关键帧完整事务回滚归第六项，最终动画播放一致性尚待统一运行验收。
> 第五项（统一骨骼变换模型及微分运动学）六个子节点全部完成源码实施及独立静态审查，整体状态为 STATICALLY REVIEWED — OWNER ACCEPTED。统一测试及运行验收尚未执行。
> 第五项以现有 BONE_HIERARCHY、骨骼静止矩阵、JointModel、BodyPoseSnapshot、全身协调器、几何雅可比及 BodyKinematicsTracker 为基础，统一固定几何、合法构型坐标、有限变换、执行映射及微分运动学。
> 第五项按数学上下游关系依次实施：5-1 静止骨架几何与构型底座统一；5-2 有限旋转编码与解码统一；5-3 有限构型映射与原生执行映射统一；5-4 几何雅可比与求解变量映射统一；5-5 广义速度与微分运动学统一；5-6 候选、实际反馈及下游数学接口收尾。
> 第五项保留第三项已确定的人体解剖参数及第四项已确定的执行器生命周期，不新增求解器、控制器或备用生产路径。固定几何及运动学定义不得由下游动力学、动画或局部执行器反向决定。
> 第五项范围审计已覆盖主要生产数学调用链，尚未穷尽当前分支全部外部调用者及历史测试合同。原生执行映射的实际数值等价性尚待统一运行验收。
> 5-1 为 STATICALLY REVIEWED — OWNER ACCEPTED，接受基线 35bbe046c4c84f96000108d5fbc683befb9f8d7b。5-2 为 STATICALLY REVIEWED — OWNER ACCEPTED，接受基线 c608cbeefd49ef89b20372ca2e8b1e94c574832b。5-3 为 STATICALLY REVIEWED — OWNER ACCEPTED，接受基线 3ca2ef9804ea8bc3a5064e66e999f063e6cad98b。5-4 为 STATICALLY REVIEWED — OWNER ACCEPTED，接受基线 07409451df07985642c1c0165b76d5bdfcbb650e。5-5 为 STATICALLY REVIEWED — OWNER ACCEPTED，接受基线 1dcd1a4f21bb08ba7d4fe83713635dc8e8f9d849。5-6 为 STATICALLY REVIEWED — OWNER ACCEPTED，接受基线 5eaf0d67611ee8a89abbbb2160d16692bf0ffaf7。
> 5-1 在现有 BodyPoseSnapshot 中增加 bone_rest_lengths 与 root_to_armature_matrix 两个可选几何字段。生产 joint-space 快照使用既有 Bone 静止长度及普通对象父级装配关系，不新增几何类型或管理器。
> 有限候选使用固定 Root 与 Armature 装配关系及内部 root 静止矩阵，删除非骨盆局部平移的历史继承。骨盆保留现有平移自由度，其他骨骼保留固定静止偏移及现有旋转参数化。
> 分段局部质心、有限两骨初始化、实际惯性及候选惯性统一消费静止骨长，复用既有局部质心及惯性公式。保留独立非 joint-space 历史快照的既有名义长度兼容语义。
> 5-1 不修改解剖参数、人体尺寸、有限旋转编码、原生约束执行空间、雅可比、微分运动学或动力学公式。任意外部装配变换的支持及实际运行等价性不在本轮新增机制处理范围内。
> 5-1 已通过独立静态审查并获负责人接受，未执行测试、Blender 或数学实验。
> 5-2 将骨盆及人体关节有限求解变量统一为相对于源构型的合法 XYZ Euler 坐标增量。Root 保留原有世界 SO(3) 旋转向量增量，现有变量顺序、解剖自由度及候选维数保持不变。
> chart_coordinates 直接编码已选定 Euler 坐标与源坐标之差，evaluate_candidate 直接解码对应坐标增量。删除截取局部旋转向量分量的旧编码及参考旋转重复转换，保持合法坐标图内的有限编码和解码一致性。
> 动作及参考快照的解剖关节参考使用既有 Euler 坐标域，有限两骨种子转换为 XYZ Euler 坐标后进入统一编码。初始 ROM 投影结果直接重新编码，保留既有投影次数、解剖约束、原生铰链上下界及失败语义。
> 5-2 保留现有实际 SO(3) 相对旋转测量、源构型一阶切空间映射、有限差分求解过程及固定骨架几何。不宣称 Euler 参数化全局无奇异，原生执行映射、完整雅可比及微分运动学分别留待 5-3、5-4 和 5-5。
> 5-2 已通过独立静态审查并获负责人接受，未执行测试、Blender 或数学实验。
> 5-3 区分动作足部旋转参考、有限人体构型及最终原生执行命令。动作提供的世界 Euler 旋转参考作用于固定装配后的中立足部骨骼朝向，有限候选及既有两骨种子使用相同的乘法顺序，不重复叠加候选 Root 旋转。
> 足部和手部最终旋转执行命令统一取自协调候选的末端骨骼世界旋转。足部原生 COPY_ROTATION 由 WORLD 到 LOCAL 调整为 WORLD 到 WORLD，保留既有足部旋转继承配置、约束类型、REPLACE 模式及完整原生执行权重。
> Leg IK 初始化及显式复位使用 Armature 世界变换和足部静止骨骼矩阵确定中立控制器朝向。自由足部执行、接触建立及接触维持继续消费显式世界旋转，原有实际写入数学、物理接触锚点及接触生命周期保持不变。
> 5-3 保留 5-1 固定骨架几何、5-2 有限旋转坐标、WBC 控制权、原生 IK 求解及实际物理关节反馈。不新增执行器或兼容路径，历史独立调用的旋转参数合同及原生数值可实现性留待统一测试和运行验收。
> 5-3 不修改几何雅可比、微分运动学、人体解剖参数、动作数学、动画持久化、逻辑帧事务或动力学公式。
> 5-3 已通过独立静态审查并获负责人接受，未执行测试、Blender 或数学实验。
> 5-4 保留现有完整 63 列几何雅可比及默认 57 维合法有限候选变量。完整几何切空间、合法有限构型坐标及原生执行权限保持不同职责，不新增雅可比接口或求解器。
> 保留源构型一阶坐标映射，在当前有限候选处使用 Root SO(3) 左雅可比及当前 Euler 坐标的合法轴微分映射。CoM 残差解析导数使用当前几何雅可比与当前坐标微分映射的乘积，并保留既有不可用列及单侧求解方向合同。
> 头部软参考的有限差分直接计算原有旋转误差函数的负导数，复用现有两侧候选，不增加候选求解次数。保留其他残差有限差分、权重、优先级、迭代预算及线搜索。
> 区分源构型一阶切空间增量与最终有限旋转变化反馈。线性质心位移及线性角动量估计使用同一源构型的一阶映射，不覆盖实际有限候选结果，不新增反馈字段。
> 5-4 不修改固定骨架几何、有限构型解码、原生执行映射、ROM、微分运动学、时间合同或动力学公式。Euler 奇异点及旋转对数分支处的可微性限制仍然存在，实际数值一致性尚待统一运行验收。
> 5-4 已通过独立静态审查并获负责人接受，未执行测试、Blender 或数学实验。
> 5-5 将生产 joint-space 实际快照的局部旋转范围统一为骨盆及十七个解剖关节，与有限候选的十八个非内部 root 骨骼旋转一致。骨盆不新增为 ROM 解剖关节，内部 root 保持固定。
> 在现有 BodyVelocityState 中增加 pelvis_local_linear_velocity 和 measurement_interval_sec 两个可选字段。骨盆局部平移差分使用统一有限构型的 parent-rest 坐标，保留原有骨盆世界线速度及 SO(3) 局部相对旋转变化率。
> 微分运动学使用真实快照时间间隔，取消无效时间替代及以当前数据伪造缺失历史的补偿。保留明确的首帧零速度条件，初始条件不登记为已经完成的测量区间。
> 相邻区间的 Root、CoM 及 Root 角加速度估计使用测量区间中心之间的时间尺度。历史双端点差分保留完整采样时长和实际测量区间，不将区间割线估计宣称为精确瞬时端点速度。
> 5-5 保留现有 Tracker 提交合同、固定骨架几何、有限旋转坐标、原生执行映射、几何雅可比及动力学公式。完整下游接口一致性归 5-6，事务提交归第六项，动力学统一归第七项。
> 5-5 已通过独立静态审查并获负责人接受，未执行测试、Blender 或数学实验。
> 5-6 完成现有差分接口的双向分段、关节及末端身份合同，生产 joint-space 差分使用两端实际几何及完整十八个非内部 root 骨骼旋转，不新增独立验证模块或 Bridge 准入门禁。
> 实际执行构型与有限候选统一消费现有快照惯性计算入口，使用各自的 BodyPoseSnapshot、BodyVelocityState 及同一惯性模型。实际生产惯性不再重新读取 Blender 骨架，保留独立历史骨架惯性接口。
> 快照惯性计算取消缺失分段跳过、缺失旋转单位四元数替代及缺失速度零动量补偿，保留无速度输入时的几何初始化语义及非 joint-space 历史快照的名义骨长合同。
> Bridge 参考历史直接消费真实 measurement_interval_sec 确定既有线性外推的时间参数，首帧初始化条件继续使用其状态时间。保留现有参考历史结构、端点估计、Tracker 提交及实际反馈。
> 5-6 不修改固定骨架几何、有限构型、原生执行映射、雅可比、差分公式、动作、接触、动画或动力学公式。端点构型与区间速度组合所得的角动量仍属于既有估计，完整动力学数学归第七项。
> 5-6 已通过独立静态审查并按连续推进规则接受，未执行测试、Blender 或数学实验。第五项六个节点全部完成源码实施及独立静态审查，整体状态为 STATICALLY REVIEWED — OWNER ACCEPTED。历史接口兼容性、实际数值一致性及运行表现仍待统一验收。完整逻辑帧事务提交归第六项，端点构型与区间速度组合所得的角动量近似及完整人体动力学归第七项。
> 第六项（完整逻辑帧状态提交边界）已完成主要生产调用链及现有事务依赖范围审计，按六个子节点登记实施范围，整体状态为 STATICALLY REVIEWED — OWNER ACCEPTED。
> 第六项复用既有 Scene Transaction Integrity 六层体系、WBC 场景补偿、原生下肢局部操作保护、Tracker 预计算与 Bridge 历史发布合同，统一完整逻辑帧的资源身份、入口快照、恢复验证、动画持久化、跨帧发布及最终提交语义。
> 第六项按实施依赖顺序划分为：
> 6-1 完整逻辑帧资源身份与写入范围收敛。
> 6-2 逻辑帧入口及权威快照统一。
> 6-3 场景恢复顺序及既有失败分类收敛。
> 6-4 Tracker 与 Bridge 跨帧状态共同发布。
> 6-5 完整逻辑帧唯一提交基础设施。
> 6-6 动画持久化可逆写入、恢复及最终接入。
> 第六项不新增第二套事务体系、事务协调器、失败状态机、恢复管理器或独立准入系统。完整逻辑帧提交前失败与已提交后的不可逆清理失败必须保持不同语义，复用现有 FAILED 隔离及 CLEANUP_PENDING 合同。
> 负责人进一步限定：10-B 既有 Layer 1–6 继续承担上肢事务职责，不扩张为全身业务事务系统。Root、下肢、动画、Tracker 和 Bridge 历史的具体数据及操作继续由现有所属模块管理。完整逻辑帧统一提交仅通过后续独立审定的最小生命周期接口接入既有事务，不扩大上肢事务上下文、资源注册表或快照的业务所有权。
> 第六项范围审计覆盖主要生产帧路径、现有六层事务相关入口及主要资源、动画和状态发布依赖，尚未穷尽全部历史独立调用、外部 Blender 扩展及动态故障注入合同。
> 6-1 至 6-6 全部完成源码实施及独立静态审查，按负责人已批准的连续推进合同接受。第六项整体状态为 STATICALLY REVIEWED — OWNER ACCEPTED，尚未执行统一运行验收。
> 6-1 前置漏洞修复，提交
> 5d5e976b2b03973916c4b3086eb892779238e6b0，
> 已获负责人接受，保留源码成果。
>
> 6-1 在现有下肢模块中增加唯一只读绑定解析函数，统一实际约束绑定、控制器对象身份及外部 Armature 借用核对。下肢初始化不再删除错误类型的同名对象，不再删除无关名称的原生约束。
> 下肢初始化、复位、实际执行、接触控制、WBC 快照及动画清理消费已核对的资源身份。下肢既有局部快照保留原始对象及骨骼身份，恢复写入不得作用于同名替换资源。
> WBC 正式帧入口要求已经初始化的上下肢绑定，保留独立上肢接口的既有资源初始化行为。Bridge 实际执行反馈消费当前骨架的控制器绑定。
> 6-1 不修改 10-B 六层源码、上肢事务上下文、资源注册表或既有恢复状态机，不改变人体数学、动作时间、完整事务提交、动画回滚及跨帧状态发布。初始化完整原子性、完整帧恢复和实际运行一致性尚未验收。
>
> 正式 6-1 收敛当前人体的 Root、Armature、
> 上下肢实际控制器绑定及足部网格身份，
> 统一现有执行、测量、局部恢复及动画持久化
> 所涉及的原始资源引用与合法写入范围。
> 资源身份解析与资源身份复核保持不同职责。
> Tracker 不再通过全局控制器名称独立读取接触状态。
> 动画持久化消费已确定的原始执行资源，
> 不扩大既有动画通道范围。
> 保留 10-B 上肢六层事务体系及其业务所有权，
> 不新增第二套资源管理或事务协调机制。
> 本节点不改变人体数学、完整帧权威快照时机、
> 恢复顺序、动画可逆写入、跨帧状态发布
> 及最终逻辑提交边界。
>
> 本节点未执行测试、Blender 或数学实验。
>
> 第六项独立静态审查通过基线：
>
> 6-1：02718fdaa9ede358fc9f82d197649d6f5f816b65。
> 6-2：4d0ce86e3be94830726bad18086f751c55e8fea0。
> 6-3：3eb568f66959006856878f532b4553875a5236ff。
> 6-4：fd03701a39a1a19be5f12dea67153f9dbfb81a49。
> 6-5：81156acf971a6e2590a5ee74778f140d81deb62f。
> 6-6：8f9067ca9eb49b481e103c10384c6dd0dcc60a7f。
>
> 6-6主体实施证据：
> 950009e0e47f4d1c586b9c98c9f2d78189c75b05。
>
> 完整逻辑帧继续使用既有Layer 1唯一事务提交及失败裁决边界。WBC、Tracker、Bridge及动画业务保留各自数据所有权，通过调用局部生命周期接口接入，不扩张10-B上肢事务上下文及资源注册表。
>
> 正常逻辑帧依次完成实际人体执行、实际反馈准备、跨帧状态准备、既有提交准备、跨帧共同发布、可选动画输出及唯一逻辑提交确认，之后才执行不可逆资源清理。
>
> keyframe=False与keyframe=True共享同一人体运动及逻辑提交链。动画是最终输出，不是人体运动决策或动力学计算的上游依赖。
>
> 提交前失败按照既有失败分类及恢复合同处理。正常恢复顺序为历史恢复、原始资源身份核验、动画恢复、原始场景时间恢复、WBC及上肢恢复、依赖图求值和最终完整性验证。无法证明完整恢复时保留真实失败证据及既有隔离。
>
> COMMITTED之后不得撤销已经提交的人体状态、历史及动画输出。提交后不可逆清理继续遵守既有CLEANUP_PENDING合同。
>
> Blender原有动画资源必须保留身份及业务状态。对于具有源码依据且无法通过现有公开RNA接口安全恢复的具体动画写入，允许在首次动画写入之前精确拒绝，不扩大为全局动画准入系统。
>
> Blender原生Slot handle分配计数允许单调推进，不要求复用已撤销资源的编号。该例外不扩张至原有Slot身份、动画绑定、关键点或其他业务状态。
>
> 第六项全部六个节点完成源码实施及独立静态审查。未执行测试、Blender或数学实验。实际运行、动态故障恢复、动画播放一致性及性能仍待统一验收。
>
> Bridge人体运动链职责拆分四个节点均已完成源码实施及独立静态审查。第一项至第六项的既有静态审查结论保持不变。Bridge拆分不属于新的正式大节点。第七项统一人体动力学四个节点已全部完成源码实施及独立静态审查。
>
> Bridge拆分按现有业务依赖划分为四个节点：
>
> 1. 时间解析与人体质量参数核验。
> 2. 接触准备及实际接触确认。
> 3. 全身构型协调。
> 4. 动力学参考及实际反馈。
>
> Bridge保留数据流转、接口转换、接口一致性核验、调用调度、结果装配及自身跨帧状态发布职责。
>
> 拆分只迁移现有业务实现，不改变人体数学、物理公式、控制权、运动策略、既有接口合同及完整逻辑帧提交语义。
>
> 原有动画持久化业务暂时保留原位，并登记待迁移标记。暂时保留不代表认可其长期归属。动画不作为本轮Bridge拆分的收尾条件。
>
> 第七项完成后，由ChatGPT独立审计全仓库中的动画业务、资源所有权、调用关系及生命周期接口，再由执行Agent根据审定清单统一标记。完成全仓库审计前，不决定动画模块的最终物理结构。
>
> 动画表现层不纳入人体一致性第一项至第七项，不新增第八项，不重新开启已完成节点。
>
> 第七项已完成源码实施及独立静态审查，尚未执行统一数学及动态运行验收。
>
> 人体一致性第一项至第七项全部完成源码实施及独立静态审查。
>
> Bridge职责拆分四个节点全部完成源码实施及独立静态审查。
>
> 整体状态：
>
> STATICALLY REVIEWED — HUMAN CONSISTENCY IMPLEMENTATION COMPLETE。
>
> 最新通过的生产源码基线：
>
> c09d1e7d6f1fdd026f583331d172e8cf6205f1a5
>
> 当前状态仅代表源码实施及静态审查完成，不代表数学精度、数值稳定性、历史动作回归、性能或Blender实际动画效果已经通过验收。
>
> 既有第一项至第七项的范围及编号保持不变，不新增第八项，不重新开启已完成节点。
>
> 动画专项已完成整体静态审查，
> 后续统一验收继续作为独立工作范围执行。
>
> 禁止新增测试及运行门禁。禁止运行测试、Blender、数学实验或四级回归。禁止合并master。
>
> 历史证据与既有验收记录保持不变。历史任务及测试 PASS 不产生当前执行授权。

### 全身统一架构收敛实施顺序

1. 初始帧与连续帧统一求解生命周期。
2. Bridge多重生产路径及控制权收敛。
3. 人体解剖约束及多重标准统一。
4. 动作模块及执行器生命周期收敛。
5. 统一骨骼变换模型及微分运动学。
6. 完整逻辑帧状态提交边界。
7. 整体刚体与多关节人体动力学统一。

### 第三项人体解剖约束权威问题登记

以下十个子节点为第三项内部范围。3-1 为 STATICALLY REVIEWED — OWNER ACCEPTED，接受基线 b1423e644a6f34a84c543b5e5942cca2390d260a。3-2 为 STATICALLY REVIEWED — OWNER ACCEPTED，接受基线 9493e447305770171e293dcae9b71cbcb7160c51。3-3 为 STATICALLY REVIEWED — OWNER ACCEPTED，接受基线 d7bb35fcb9b1adc3eaf6d13996f7fca5bdd4ffc4。3-4 为 STATICALLY REVIEWED — OWNER ACCEPTED，接受基线 ef03474471d9842d1104f5be36372a3dfa71e245。3-5 为 STATICALLY REVIEWED — OWNER ACCEPTED，接受基线 460f44d09eb88a6d56a7d353a2406698aa71d4df。3-6 为 STATICALLY REVIEWED — OWNER ACCEPTED，接受基线 9b2fb1494c1aa600d7a75220926f9becb047d133。3-7 为 STATICALLY REVIEWED — OWNER ACCEPTED，接受基线 54b4f245d8f1a658ed889a468edadc07b0304a53。3-8 为 STATICALLY REVIEWED — OWNER ACCEPTED，接受基线 93ce9c0251c16863c52d8f1ff8062c4c1d34e0c7。3-9 为 STATICALLY REVIEWED — OWNER ACCEPTED，接受基线 7c56bdc2c4795b0ee3c84b4e0780bb309c58658a。3-10 为 STATICALLY REVIEWED — OWNER ACCEPTED，接受基线 a31ea883a0db3de970d77b5216cd08a6291643b8。登记中的源码位置指向第三项范围审计时的源码。

- **3-1 人体解剖运动方向与实际骨骼局部坐标轴统一。** 解剖运动方向与实际局部轴向不一致，涉及轴向正负、肩带运动轴和左右镜像。参见 `src/motion/joint_limits.py:636–893`、`src/rig/builder.py:24–51`、`src/rig/builder.py:120–131`。
- **3-2 解剖关节与原生执行器上下界统一。** 膝肘解剖限制、原生限制及 Bridge 附加限制存在多重标准。参见 `src/motion/joint_limits.py:713–726`、`src/motion/joint_limits.py:819–833`、`src/rig/ik.py:179–184`、`src/scene_transaction_integrity/layer4/setup.py:142–153`、`src/motion/kinematic_bridge.py:1427–1448`。
- **3-3 骨骼几何、关节范围与四肢可达性统一。** 固定可达距离未由统一骨骼几何和关节合法范围推导。参见 `src/rig/ik.py:51–59`、`src/rig/arm_ik.py:45–56`、`src/rig/foot_contact.py:43–70`、`src/motion/whole_body_controller.py:961–1077`、`src/motion/kinematic_bridge.py:1550–1590`。
- **3-4 解剖DOF、非独立活动轴与数值松弛语义统一。** 解剖自由度、非独立活动轴、数值松弛量和投影语义待统一。参见 `src/motion/joint_limits.py:246–249`、`src/motion/joint_limits.py:315–318` 及肘膝关节规范。
- **3-5 候选构型与实际构型的ROM数值标准统一。** 候选与实际构型使用不同数值标准，需明确同一合法域下的精度语义。参见 `src/motion/joint_limits.py:216–221`、`src/motion/joint_limits.py:400–404`、`src/motion/kinematic_bridge.py:1427–1448`、`src/motion/kinematic_bridge.py:1740`、`src/motion/whole_body_controller.py:914`。
- **3-6 复合旋转约束及数学投影一致性。** 复合角度、椭圆约束、非对称方向及投影的一致性待处理。参见 `src/motion/joint_limits.py:258–278`、`src/motion/joint_limits.py:322–355`。
- **3-7 JointLimitSpec关节规范数据合法性。** 关节规范的有限性、DOF、上下界和复合参数合法性存在缺口。参见 `src/motion/joint_limits.py:193–214`、`src/motion/joint_limits.py:216–285`。
- **3-8 JointModel完整性、验证与违规反馈合同。** 模型完整性、缺失骨骼、未知关节、重复定义和违规反馈合同待收敛。参见 `src/motion/joint_limits.py:387–583`、`src/motion/joint_limits.py:910–921` 及 `JointViolation.max_excess_deg`。
- **3-9 权威人体模型在各执行模块间的统一传递。** 现有模型未完整贯穿原生执行器配置。参见 `src/motion/whole_body_controller.py:326–354`、`src/rig/ik.py:113–188`、`src/rig/arm_ik.py:71–98`、`src/scene_transaction_integrity/wiring.py:949–987`、`src/scene_transaction_integrity/layer4/setup.py:136–153`、`src/motion/kinematic_bridge.py:1982–2000`。
- **3-10 ROM数学投影与生产姿态写入权分离。** 历史独立 ROM 写入接口仍存在。正式 Bridge 生产路径已禁止执行后 ROM 截断。参见 `src/motion/joint_limits.py:533–567`、`src/motion/whole_body_controller.py:930–934`、`src/motion/kinematic_bridge.py:2523–2532`。

### 第四项动作模块及执行器生命周期权威问题登记

第四项范围审计及节点划分已获项目负责人批准。审计基线为 `7c56bdc2c4795b0ee3c84b4e0780bb309c58658a`，进入第四项前的第三项源码收尾基线为 `a31ea883a0db3de970d77b5216cd08a6291643b8`。以下源码位置对应第四项范围审计基线。

- **4-1 执行器创建权与运行上下文收敛。** 五种正式 MotionAction 已接收共享执行器，但在运行上下文缺少执行器时仍自行创建 KinematicBridgeExecutor。参见 `src/motion/framework.py:516–550`、`src/motion/framework.py:1033–1041`、`src/motion/terrain_walk.py:966–974`、`src/motion/run_cycle.py:105–113`、`src/motion/sprint_start.py:148–156`、`src/motion/sprint_brake.py:120–128`。
- **4-2 序列初始化生命周期收敛。** MotionPlanner 直接初始化 Root、重置骨架并配置 Leg IK，随后创建 Bridge 和 WBC，WBC 再次配置 Leg IK。需收敛初始化职责及调用顺序。参见 `src/motion/framework.py:1780–1834`、`src/motion/kinematic_bridge.py:2003–2034`、`src/motion/whole_body_controller.py:325–358`。
- **4-3 历史动作生成器入口收敛。** 三个历史步行生成器已使用 Bridge 执行帧，但分别管理骨架重置、Leg IK 配置、动画清理及执行器创建。参见 `src/motion/walk_cycle.py:76–99`、`src/motion/forward_walk.py:101–129`、`src/motion/start_stop_walk.py:302–325`。
- **4-4 连续动作衔接与结束生命周期。** 现有动作结果继承、Bridge 跨帧状态重置及 WBC 骨架控制重置具有不同职责，需收敛调用关系，确保动作衔接不被解释为新序列初始化。参见 `src/motion/framework.py:1913–2108`、`src/motion/kinematic_bridge.py:2051–2078`、`src/motion/whole_body_controller.py:1181–1187`。
- **4-5 动画资源生命周期收敛。** 现有 Root、骨架及 Leg IK 动画清理由历史工具函数承担，上肢控制器动画清理由 MotionPlanner 单独承担。需收敛资源生命周期、所有权及实际执行结果的持久化关系。参见 `src/motion/walk_cycle.py:57–73`、`src/motion/framework.py:1835–1896`。

4-1 为 STATICALLY REVIEWED — OWNER ACCEPTED，接受基线 37da323d74abecd4b1adc2734285a75d55baaa38。4-2 为 STATICALLY REVIEWED — OWNER ACCEPTED，接受基线 618a0b0bdcd8552e4b1e5f888c3354302c2722cd。4-3 为 STATICALLY REVIEWED — OWNER ACCEPTED，接受基线 6bf23302f8c2ff69d631b58f60fb0c3a23bdcf33。4-4 为 STATICALLY REVIEWED — OWNER ACCEPTED，接受基线 7582f769e6a986dd917fd7d8ab289c8bc150ecd1。4-5 为 STATICALLY REVIEWED — OWNER ACCEPTED，接受基线 afe50e0bb3387717612569d8d6bacd1b5024f918。第四项按上述顺序实施，动画资源生命周期最后实施。

当前范围审计不改变既有十六项历史 Finding 的编号、关闭状态及证据，也不授权新增测试、门禁或生产实现。

### 第五项统一骨骼变换模型及微分运动学权威问题登记

第五项主要生产数学调用链审计基线为 `afe50e0bb3387717612569d8d6bacd1b5024f918`。负责人批准按固定几何、旋转坐标、有限变换、微分映射及实际运动学反馈的依赖顺序实施六个子节点。以下源码位置均对应上述审计基线。

- **5-1 静止骨架几何与构型底座统一。** 有限构型重建隐式继承非骨盆局部平移，并从内部 Root 骨骼实际变换反推 Armature 装配关系；分段质心及惯性计算的几何来源未完全统一。参见 `src/motion/body_kinematics.py:199–238`、`src/motion/body_kinematics.py:394–436`、`src/motion/body_kinematics.py:598`、`src/motion/rigid_link.py:312`、`src/motion/kinematic_bridge.py:1254–1270`、`src/motion/kinematic_bridge.py:1348–1360`、`src/motion/kinematic_bridge.py:1404–1480`、`src/motion/kinematic_bridge.py:1577–1582`、`src/motion/body_inertia.py:730–736` 及 `compute_whole_body_inertia_from_snapshots`。
- **5-2 有限旋转编码与解码统一。** 合法 Euler 自由度与局部旋转向量分量被混用，有限旋转编码和解码可能不保持物理构型等价。参见 `src/motion/kinematic_bridge.py:1270–1295`、`src/motion/kinematic_bridge.py:1418–1431`、`src/motion/kinematic_bridge.py:1557–1561`、`src/motion/kinematic_bridge.py:1631–1644`。
- **5-3 有限构型映射与原生执行映射统一。** 物理相对旋转与 Blender 实际局部执行属性需要明确对应，特别是足部旋转继承、上下肢 COPY_ROTATION 空间及原生 IK 命令转换。参见 `src/rig/ik.py:231–241`、`src/scene_transaction_integrity/layer4/setup.py:296–298`、`src/motion/kinematic_bridge.py:1462–1467`、`src/motion/kinematic_bridge.py:1770–1840` 及 `WholeBodyController._execute_frame_dispatch`。
- **5-4 几何雅可比与求解变量映射统一。** 现有完整几何切空间与合法有限求解变量之间的映射尚未统一，需保证解析几何雅可比、有限构型参数化及现有有限差分残差的数学对应。参见 `src/motion/body_kinematics.py:1130–1372`、`src/motion/kinematic_bridge.py:1270–1300`、`src/motion/kinematic_bridge.py:1330–1347`、`src/motion/kinematic_bridge.py:1670–1710`、`src/motion/kinematic_bridge.py:1850–1860`。
- **5-5 广义速度与微分运动学统一。** 实际与候选快照的骨盆局部旋转数据范围不同，微分函数存在无效时间及缺失历史的隐式补偿；区间测量、局部切空间速度与瞬时广义速度需要统一定义并区分用途。参见 `src/motion/body_kinematics.py:624–637`、`src/motion/body_kinematics.py:753–894`、`src/motion/body_kinematics.py:935–1066`、`src/motion/kinematic_bridge.py:1473–1480`。
- **5-6 候选、实际反馈及下游数学接口收尾。** 核对前五个节点的固定几何、有限构型及微分运动学合同在候选快照、实际快照、Tracker、质心动量矩阵及现有惯性接口中的完整传递。参见 `src/motion/kinematic_bridge.py:2419–2520`、`src/motion/kinematic_bridge.py:2990–3040`、`src/motion/kinematic_bridge.py:3217–3332`、`src/motion/body_inertia.py:921–1415`。

5-1 为 STATICALLY REVIEWED — OWNER ACCEPTED，接受基线 35bbe046c4c84f96000108d5fbc683befb9f8d7b。5-2 为 STATICALLY REVIEWED — OWNER ACCEPTED，接受基线 c608cbeefd49ef89b20372ca2e8b1e94c574832b。5-3 为 STATICALLY REVIEWED — OWNER ACCEPTED，接受基线 3ca2ef9804ea8bc3a5064e66e999f063e6cad98b。5-4 为 STATICALLY REVIEWED — OWNER ACCEPTED，接受基线 07409451df07985642c1c0165b76d5bdfcbb650e。5-5 为 STATICALLY REVIEWED — OWNER ACCEPTED，接受基线 1dcd1a4f21bb08ba7d4fe83713635dc8e8f9d849。5-6 为 STATICALLY REVIEWED — OWNER ACCEPTED，接受基线 5eaf0d67611ee8a89abbbb2160d16692bf0ffaf7。

第五项不重新定义人体解剖参数，不修改接触物理、动作数学及动画资源生命周期。完整逻辑帧事务提交归第六项，整体刚体及多关节动力学数学归第七项。上述问题登记不改变既有十六项历史 Finding 的编号、关闭状态及证据。

### 第六项完整逻辑帧状态提交边界权威问题登记

第六项主要生产调用链范围审计基线为 `1dcd1a4f21bb08ba7d4fe83713635dc8e8f9d849`，审计期间第五项 5-6 完成实施并通过独立静态审查，最新登记基线为 `5eaf0d67611ee8a89abbbb2160d16692bf0ffaf7`。5-6 未修改第六项涉及的事务控制流。以下源码位置对应登记基线或其中未发生变化的文件。

- **6-1 完整逻辑帧资源身份与写入范围收敛。** 下肢快照、执行及动画持久化的对象来源尚未完全统一，既有下肢资源初始化存在同名对象复用及错误类型对象删除风险。统一实际约束绑定、原始资源身份及既有资源授权，明确完整逻辑帧写入范围。参见 `src/motion/whole_body_controller.py:441–468`、`:549–579`、`src/rig/ik.py:84–175`、`:403–465`、`src/rig/foot_contact.py:80–170`、`src/scene_transaction_integrity/layer3/controller_ownership.py:30–86`、`:181–248` 及 `layer3/resource_contracts.py:32–70`。
- **6-2 逻辑帧入口及权威快照统一。** 部分动作在现有 WBC 快照之前执行 scene.frame_set，地形动作未使用相同时间推进路径。WBC、原生下肢及 Layer 5 快照存在覆盖范围与捕获时机差异。统一完整逻辑帧入口和权威恢复基线，保留目标时间环境查询语义及必要局部操作保护。参见 `src/motion/framework.py:1065`、`run_cycle.py:159`、`sprint_start.py:180`、`sprint_brake.py:166`、`walk_cycle.py:169`、`forward_walk.py:147`、`start_stop_walk.py:353`、`terrain_walk.py:1046–1057`、`whole_body_controller.py:514–718` 及 `src/scene_transaction_integrity/layer5/snapshot_capture.py:171–387`。
- **6-3 场景恢复顺序及既有失败分类收敛。** WBC 执行异常与事务提交准备异常具有不同补偿顺序，现有局部恢复裁决不能完整证明 Root、FK、上下肢和接触元数据共同恢复。统一恢复执行及完整性验证，复用既有身份核验、FAILED 分类和隔离合同。参见 `src/motion/whole_body_controller.py:584–767`、`src/scene_transaction_integrity/layer1/transaction_coordinator.py`、`layer1/transaction_commit.py`、`layer5/rollback_execution.py` 及 `layer5/rollback_verification.py`。
- **6-4 Tracker 与 Bridge 跨帧状态共同发布。** Tracker 历史及前驱与 Bridge 帧、时间、接触、实际动力学来源、独立参考历史及 Root 编码依次发布，缺少共同失败补偿。统一正常跨帧状态的准备、发布及恢复，不重新计算已准备的数学结果。参见 `src/motion/body_kinematics.py` 中 `BodyKinematicsTracker.update`，及 `src/motion/kinematic_bridge.py:2936–2965`。
- **6-5 完整逻辑帧唯一提交基础设施。** WBC 与 Arm Rig 局部事务已经提交后，仍有动画及跨帧状态写入；现有重新初始化标记不能替代完整恢复。统一前述组件的可逆准备及最终提交，区分提交前失败、恢复失败、完整提交及提交后清理挂起，收敛正式动作及历史生产入口。参见 `src/motion/kinematic_bridge.py:2757–2965`、`src/motion/whole_body_controller.py:686–767`、`src/scene_transaction_integrity/layer1/transaction_coordinator.py`、`layer1/transaction_commit.py`、`layer1/post_commit_cleanup.py`、`layer2/transaction_states.py` 及 `wiring.py:872–914`。
- **6-6 动画持久化可逆写入、恢复及最终接入。** Root、PoseBone、实际绑定控制器、约束影响权重及插值修改当前发生于 WBC 事务提交之后，缺少完整失败帧动画补偿。覆盖 AnimationData、Action、Slot、Channelbag、FCurve 及被新增或覆盖的关键点，不污染既有外部动画或无关通道。参见 `src/motion/kinematic_bridge.py:2797–2933`，以及既有动画数据读取和验证参考 `src/scene/playground_asset_preservation.py`。

原登记问题映射：

6-1：01。
6-2：02、03。
6-3：03、04、08。
6-4：06。
6-5：07、08。
6-6：05及全链收尾。

6-1 至 6-6 全部完成源码实施及独立静态审查，按负责人已批准的连续推进合同接受。第六项整体状态为 STATICALLY REVIEWED — OWNER ACCEPTED，尚未执行统一运行验收。

第六项仅负责现有完整逻辑帧的工程一致性，不重新定义人体数学、解剖约束、动作意图、接触物理或动力学算法。不扩大为整个动作序列的全量回滚，不擅自恢复外部环境资产，不重新拆分或合并已经完成的六层事务体系。具体新增或修改的函数、字段及事务接线必须由对应子节点 TASK 单独审定。上述问题登记不改变既有十六项历史 Finding 的编号、关闭状态及证据。

6-1 已完成源码实施及独立静态审查，
审查通过基线为
02718fdaa9ede358fc9f82d197649d6f5f816b65。

6-2 收敛统一逻辑帧时间推进接口。
运动规划以当前实际状态和环境感知为输入，
场景时间推进发生于现有上肢与WBC权威
恢复基线建立之后。
WBC与Layer5保持各自业务快照所有权，
原生下肢局部操作保护保持不变。
Bridge仅传递时间接口，不新增时间管理、
全身快照或事务恢复所有权。
现有上肢事务仅接入必要的外部时间恢复接口，
不扩张Layer1–6业务范围。
完整场景恢复及失败分类继续归6-3。

6-2至6-6全部完成源码实施及独立静态审查，尚未执行统一运行验收。
Bridge职责拆分延后至整个第六项完成之后。

未执行测试、Blender或数学实验。

### Bridge 职责边界专项审计（第六项完成后复核，暂不实施）

审计日期：2026-12-03。
源码基线：
02718fdaa9ede358fc9f82d197649d6f5f816b65。

依据 ARCHITECTURE.md 第五节及
ARCHITECTURE_SYNC.md 中既有职责定义，
Bridge 负责协调调用、接口数据转换、
接口一致性核验、结果装配及跨帧状态发布，
不得独立建立人体模型或决定人体运动。

当前 src/motion/kinematic_bridge.py 共3656行。
代码行数仅作为审计定位依据，
不构成拆分门禁。

#### 合法职责

保留运动意图中间数据结构、
上下游接口数据转换、
跨模块接口一致性核验、
全身协调器调用、动力学调用、
WBC执行调度、Tracker采样调用、
结果装配及自身跨帧状态发布。

保留以下接口转换函数中的合法转换职责：

convert_planned_pose_to_wbc_targets；
convert_body_motion_to_dynamics_state；
convert_effective_contacts_to_force_constraints。

接口转换不得演变为独立人体运动决策。

#### 已确认的职责集中问题

1. 全身构型协调实现。

coordinate_articulated_planned_pose，
当前972–2072行。

涉及有限构型候选重建、ROM约束、
执行器约束、接触约束、雅可比、
残差迭代、候选初值及最终构型决策。

该函数是既有唯一全身协调实现，
不是第二条求解路径。

问题在于其业务实现物理集中于Bridge文件。

后续应按全身协调器与统一人体模型职责
进行独立审计，不得复制求解器，
不得直接整体迁入WBC。

2. 时间职责。

execute_frame，当前2278–2326行。

当前承担帧号、时间及dt解析，
时间间隔选择和连续性核验。

运动规划与统一运行上下文
负责时间和参考运动区间。

Bridge保留跨接口时间一致性核验，
不得建立独立时钟，
不得新增世界时间管理职责。

3. 接触及环境职责。

execute_frame，当前2424–2586行；
_prepare_frame_result，当前3057–3222行。

涉及四肢接触解析、接触锚点、
环境表面身份、摩擦参数、
持续接触复核、接触生命周期晋升
及实际接触几何有效性判断。

环境模块提供环境事实，
接触模块负责接触业务，
Bridge负责传递输入及调用结果。

不得破坏既有接触身份、
锚点、误差及接触类型合同。

4. 动力学与参考运动职责。

convert_dynamics_result_to_motion_target，
当前650–971行；

execute_frame，当前2590–2740行。

涉及动力学结果转换、
Root与CoM几何关系、
参考运动历史外推、
参考速度、动量及角速度计算。

纯数据转换与接口一致性校验
属于Bridge合法职责。

参考轨迹预测、物理估计及人体几何推导
应归对应的运动规划、人体模型、
全身协调及动力学职责。

调用step_closed_loop_dynamics本身
属于合法调度，不属于独立动力学求解。

后续不得擅自改变原有公式。

5. 实际反馈与物理估计职责。

_prepare_frame_result，
当前3223–3258行及3290–3565行。

涉及运动学采样、惯性计算、
实际位移及区间动量误差、
端点速度与动量估计、
候选构型与实际构型一致性、
原生执行器影响权重、
Pole及骨骼旋转和关节位置验证。

Bridge保留必要调用、接口核验及结果装配。

数学估计归现有运动学及动力学模块。
实际执行反馈归WBC对应职责。
候选构型证据归全身协调器。

禁止将整个反馈函数直接迁入
Tracker或WBC形成新的职责膨胀。

6. 动画持久化职责。

_resolve_frame_animation_targets；
_write_frame_keyframes；
_apply_constraint_keyframe_interpolation。

当前2852–2997行。

涉及动画资源身份、
Root、PoseBone、上下肢控制器、
约束影响权重、Action Slot、
Channelbag、FCurve及插值写入。

动画持久化业务不等于Bridge调用调度职责。

保留4-5及6-1已形成的唯一有效写入路径。
第六项期间不提前开展物理拆分。

6-6仅处理既有动画业务的可逆性与恢复，
不得将整体场景恢复及全身事务管理
扩张为Bridge业务。

STATICALLY REVIEWED — ANIMATION CONSOLIDATION COMPLETE; UNIFIED TEST PENDING.

动画专项第一阶段已完成源码实施及独立静态审查。

第二阶段同步建立统一动画模块骨架，
并实施已审定动画业务的粗粒度物理迁移。

第二阶段粗粒度迁移完成时的历史结构包括：

src/animation/__init__.py
src/animation/sequence.py
src/animation/frame_output.py
src/animation/presentation.py

sequence.py 承载动画序列生命周期及播放设置。
frame_output.py 承载动画资源绑定、关键帧持久化、
动画数据恢复与核验。
presentation.py 承载摄像机、派生动画、
调试表现及独立回放。
__init__.py 承载统一动画业务导出。

动画模块绝对不拥有人体控制权。

现有人体数学、人体执行链及事务控制权保持不变。

第二阶段只实施粗粒度物理职责收归，
允许暂时存在未收敛的依赖及运行错误。

不因运行错误改变已审定业务归属。

动画专项第二阶段已通过独立静态审查，
并获得项目负责人验收。

第三阶段按照动画业务生命周期划分：

3-1 动画初始化与序列生命周期。
3-2 动画资源绑定与通道解析。
3-3 动画状态捕获与资源变化记录。
3-4 动画写入与插值。
3-5 动画数据恢复与核验。
3-6 摄像机及摄像机动画。
3-7 动力学及接触派生表现。
3-8 调试表现与HUD。
3-9 回放、上下游接口及导出收敛。

3-1新增 initialization.py，
承载实际动画初始化及清理业务。

人体初始化入口负责确认待清理资源，
动画初始化函数只消费上游确认的资源。

sequence.py 保留现有播放序列属性设置。

人体初始化生命周期、人体控制权及
现有动画清理语义保持不变。

3-1已通过ChatGPT独立静态审查。

3-2新增：

src/animation/frame/__init__.py
src/animation/frame/binding.py

binding.py承载动画目标解析、动画所属对象及
通道解析、Root动画旋转编码查询及FCurve读取。

人体资源身份确认及资源所有权核验
继续由既有人体执行链负责。

3-2不修改动画算法、人体控制权及
现有完整逻辑帧生命周期。

3-2独立静态审查发现一处局部迁移遗漏：
_capture_frame_animation_state的influences
数据来源未保留。

3-3新增：

src/animation/frame/snapshot.py

snapshot.py负责原始动画状态捕获、
FCurve状态捕获、动画资源身份记录、
写入后动画资源及曲线状态捕获。

binding.py继续负责动画目标及通道解析。

现有动画状态数据结构、完整逻辑帧生命周期、
人体控制权及事务裁决权保持不变。

3-2遗漏的influences数据来源
已通过3-3静态复核。

3-3已通过ChatGPT独立静态审查。

3-4新增：

src/animation/frame/writer.py

writer.py承载逐帧动画数据持久化、
关键帧写入及约束动画曲线插值业务。

writer.py复用snapshot.py的
写入后动画状态捕获接口。

现有动画写入顺序、插值算法、
异常传播、状态捕获、发布核验及
完整逻辑帧生命周期保持不变。

动画模块不拥有人体控制权。

3-4已通过ChatGPT独立静态审查。

3-5新增：

src/animation/frame/recovery.py
src/animation/frame/verification.py

recovery.py承载单条FCurve恢复及
整帧动画数据恢复业务。

verification.py承载原始动画状态核验、
动画发布结果核验及恢复权限核验。

三种核验模式继续共用现有完整核验函数，
不进行进一步拆分。

原frame_output.py的剩余业务
已完整迁移至上述两个脚本，
原脚本删除。

writer.py直接调用verification.py，
recovery.py复用verification.py，
verification.py复用snapshot.py。

现有动画恢复顺序、动画资源归属、
核验算法、人体控制权及完整逻辑帧
事务生命周期保持不变。

3-5已通过ChatGPT独立静态审查。

逐帧动画业务内部职责细分完成。

3-6复用现有src/camera目录，
将摄像机业务从presentation.py独立迁出。

controller.py负责摄像机初始化及资源配置。
presets.py负责静态机位及镜头预设。
motion.py负责摄像机运动及动画。
playback.py负责摄像机回放采样。

摄像机仅承担观察、记录及视觉表现职责，
绝对不拥有人体控制权。

摄像机FOV、焦距及投影参数
不得用于改变人体实际几何及构型。

动力学表现及调试表现中的摄像机创建业务
已分别提取至摄像机模块。

其余派生表现及HUD业务保持原位。

现有摄像机参数、运动算法、资源创建语义、
调用顺序及人体执行链保持不变。

3-6已通过ChatGPT独立静态审查。

3-7新增：

src/animation/visual/__init__.py
src/animation/visual/dynamics.py
src/animation/visual/markers.py

dynamics.py承载动力学派生表现、
向量视觉转换及对应表现资源构造。

markers.py承载控制器标记、
接触标记及标记关键帧表现。

历史脚本中的重复标记几何构造
已复用至统一标记表现模块。

共享环境材质及环境构造业务保持原位。

动力学表现集合清理不再删除摄像机对象。

数值场景、人体执行链、接触数据、
动力学求解及摄像机业务保持原有归属。

3-7已通过ChatGPT独立静态审查。

3-8新增：

src/animation/visual/debug.py
src/animation/visual/hud.py

debug.py承载调试资源初始化、
三维调试标记及对应动画表现。

hud.py承载HUD文本资源、
诊断信息展示及嵌入式回放脚本。

HUD初始化及回放显示使用现有诊断记录，
缺失数据不再使用虚假示例值替代。

HUD不拥有人体控制权及人体运动裁决权。

现有调试场景创建、人体执行、
诊断数据生产及摄像机职责保持不变。

presentation.py剩余业务已迁出，
原脚本删除。

3-8已通过ChatGPT独立静态审查。

3-9已完成以下七项接口收敛：

01 摄像机回放查询与场景时间控制分离。
02 移除摄像机跟踪中无必要的场景求值。
03 动力学派生表现消费上游准备的数据。
04 动画包与摄像机包导出边界分离。
05 表现资源查询及清理范围收敛。
06 Root动画旋转编码查询时间坐标统一。
07 动力学表现证据真实对象读取。

摄像机回放查询不再主动推进场景时间。

动力学表现模块不再调用参考调度及接触调度函数，
由现有离线场景模块提供所需数据。

动画模块不再直接导出摄像机业务接口。

表现资源查询及清理按照现有集合、
对象类型及绑定关系收敛。

Root动画旋转编码查询使用原有
Blender NLA时间映射统一比较坐标。

动力学证据采集使用真实Blender对象，
缺失必需对象时不得以理论状态冒充测量结果。

3-9已通过ChatGPT独立静态审查。

动画专项3-9验收与整体静态审查合并完成。

动画专项第一阶段、第二阶段及
第三阶段3-1至3-9全部完成源码实施
及独立静态审查。

最终源码审查通过基线：

3b5421be5ea85c465742dbb4c1e0e4cfe5a0fd42

当前状态：

STATICALLY REVIEWED — UNIFIED TEST PENDING

人体控制权及完整逻辑帧事务裁决权
仍归属于原有统一人体执行链。

动画模块与摄像机模块均不拥有人体控制权。

统一测试、数学实验及Blender动态验收
尚未执行。

### 最终模块结构

```text
src/animation/
    __init__.py
    initialization.py
    sequence.py
    frame/
        __init__.py
        binding.py
        snapshot.py
        writer.py
        verification.py
        recovery.py
    visual/
        __init__.py
        dynamics.py
        markers.py
        debug.py
        hud.py

src/camera/
    __init__.py
    controller.py
    presets.py
    motion.py
    playback.py
```

动画模块共14个Python脚本。

摄像机模块共5个Python脚本。

原frame_output.py及presentation.py
已完成业务迁移并删除。

动画专项的既定动画及摄像机控制权约束
统一记录于ARCHITECTURE_SYNC.md。
源码中的永久业务禁令继续有效。

#### 现有职责及复用依据

framework.py：
MotionPlanner、MotionRuntimeContext。

contact_model.py：
ContactRecord、MultiContactState、
evaluate_limb_contacts_from_armature。

body_kinematics.py：
sample_body_pose_snapshot、
compute_differential_velocity、
BodyKinematicsTracker。

body_inertia.py：
compute_whole_body_inertia_from_snapshots、
compute_body_centroidal_momentum_matrix。

closed_loop_dynamics.py：
step_closed_loop_dynamics。

forward_dynamics.py：
integrate_forward_dynamics_single_step。

whole_body_controller.py：
execute_frame、_execute_frame_dispatch。

上述模块为现有职责及候选复用依据，
不构成直接搬运代码的实施授权。

#### 第六项统一时间与快照语义

世界、人体、环境及四肢
共享同一连续时间轴。

运动规划依据当前实际人体状态、
环境感知与有效接触生成后续运动意图。

接触求解、动力学及全身协调
共同决定运动区间内的状态演化。

不同肢体允许不同运动轨迹、
接触状态及运动阶段，
但不得独立推进世界时间。

6-2原登记中的目标时间环境查询语义，
仅表示环境样本或预测结果
具有明确时间身份。

不表示必须先将真实人体推进至未来帧，
再执行环境感知和运动规划。

Blender scene.frame_set属于场景求值接口，
不得反向定义人体运动因果关系。

统一权威快照捕获时刻，
不等于统一各模块业务快照的所有权。

#### 实施顺序及冻结边界

项目负责人明确要求：
首先完成整个第六项，
即既有6-1至6-6全部节点。

第六项完成之后，
再专项处理Bridge职责及物理拆分。

第六项期间不得将世界时间管理、
全身权威快照、整体场景恢复、
资源授权及事务状态机等
非对应职责新增至Bridge。

其他模块同样不得承接非对应业务。

10-B Layer1–6继续承担上肢事务职责，
不得扩大为全身业务事务体系。

仅允许对应节点经过独立审定的
最小生命周期接口接入。

禁止建立第二套控制链、
人体模型、求解器、事务协调器
或恢复状态机。

本次审计登记不授权代码迁移、
新增模块、扩张第六项节点、
修改人体数学、测试或运行门禁。

状态：
STATICALLY REVIEWED — BRIDGE RESPONSIBILITY SPLIT COMPLETE。

未运行测试、Blender或数学实验。
历史独立调用及最终物理迁移目标
在第六项完成后继续独立审计。

Bridge拆分按现有业务依赖划分为四个节点：

1. 时间解析与人体质量参数核验。
2. 接触准备及实际接触确认。
3. 全身构型协调。
4. 动力学参考及实际反馈。

Bridge保留数据流转、接口转换、接口一致性核验、调用调度、结果装配及自身跨帧状态发布职责。

拆分只迁移现有业务实现，不改变人体数学、物理公式、控制权、运动策略、既有接口合同及完整逻辑帧提交语义。

原有动画持久化业务暂时保留原位，并登记待迁移标记。暂时保留不代表认可其长期归属。动画不作为本轮Bridge拆分的收尾条件。

第七项完成后，由ChatGPT独立审计全仓库中的动画业务、资源所有权、调用关系及生命周期接口，再由执行Agent根据审定清单统一标记。完成全仓库审计前，不决定动画模块的最终物理结构。

动画表现层不纳入人体一致性第一项至第七项，不新增第八项，不重新开启已完成节点。

- 节点1：时间解析与人体质量参数核验。
  c41ebcbcc4c4a0cb497b70da469d92c51c55431a
  STATICALLY REVIEWED — PASSED。
- 节点2：接触准备及实际接触确认。
  7401a57e9bbe6ca603ef5af0fec091350ff861a8
  STATICALLY REVIEWED — PASSED。
- 节点3：全身构型协调。
  88efcb70659ee3da8fab77a56cdb8d3fd3858ab2
  STATICALLY REVIEWED — PASSED。
- 节点4：动力学参考及实际反馈。
  e0a07c4174b2bd64f629b928f733cfb15e432dd6
  STATICALLY REVIEWED — PASSED。

Bridge人体运动链职责拆分已完成。

时间解析归属framework，人体质量参数一致性核验归属rigid_link。

执行前接触准备及执行后实际接触确认归属contact_model。

唯一全身构型协调函数coordinate_articulated_planned_pose完整迁移至whole_body_coordinator.py。参考构型重建与正式全身协调继续使用同一个函数实现。

原生铰链限制读取、候选构型与实际执行一致性验证归属WholeBodyController。

动力学参考构造、实际动力学反馈及端点估计、实际与预测误差计算归属closed_loop_dynamics。

Bridge继续承担数据流转、接口转换、接口一致性核验、调用调度、结果装配及自身跨帧状态发布职责。

本次拆分未改变人体数学、接触物理、动力学公式、解剖约束、原生IK/FK、运动决策控制权及完整逻辑帧提交合同。

拆分前kinematic_bridge.py共4399行，拆分完成后共2593行，累计减少1806行。代码规模变化属于职责迁移，不代表全仓库代码规模等量减少。

四个拆分节点均已通过独立静态审查，未执行测试、Blender或数学实验，不宣称动态运行验收已经完成。

### 第七项统一人体动力学权威范围登记

7-1 人体质量、惯性及动量统一。

验收基线：
d9f71bdbb4840d8a645fc506ac0ab70973cd9cdb

统一人体分段质量、质心、惯性张量、
广义速度、质心动量矩阵、
整体动量与内部动量的物理定义。

明确真实Root角速度与整体等效角速度
之间的区别及上下游消费关系。

复用第三项、第五项已经统一的人体模型、
骨骼几何、解剖约束及微分运动学。

7-2 环境、接触及外界作用力统一。

验收基线：
8afc4ea9f8ad493fb47ae14839cf2a519199d72e

统一真实环境事实、有效接触、
接触生命周期、外力、外力矩、
摩擦及接触状态变化的物理语义。

明确接触建立、维持、解除及无接触状态
对应的物理作用区间。

环境及接触模块提供真实物理条件。
受力求解器仅负责数学求解，
不得直接决定或修改人体运动状态。

7-3 多刚体动力学状态演化统一。

验收基线：
5d3d2a3b2c272c1a2250a13131ddca1d5fd42149

以Newton–Euler方程为物理基础，
统一人体构型变化、惯性变化、
内部关节运动、整体动量及状态积分。

解决现有整体刚体动力学表达
与多关节人体模型之间的一致性问题。

全身协调器继续作为人体运动构型
及运动增量的唯一决策主体。

禁止建立第二套人体模型、
第二套构型协调器或独立运动控制路径。

7-4 实际反馈及完整物理闭环统一。

验收基线：
c09d1e7d6f1fdd026f583331d172e8cf6205f1a5

统一运动参考、动力学预测、
候选构型、实际人体测量、
端点状态估计及已提交状态的身份。

统一实际运动学、惯性、动量、
接触状态及下一时刻动力学前驱。

复用第六项已经完成的完整逻辑帧
状态准备、共同发布、恢复及提交合同。

禁止通过覆盖实际测量结果、
强制修改人体构型或放宽误差标准
掩盖物理不一致。

第七项实施依赖顺序：

7-1 → 7-2 → 7-3 → 7-4。

第七项统一遵循以下职责边界：

动作规划负责运动意图。
人体模型负责统一几何及解剖约束。
环境提供真实外界物理事实。
接触模块负责接触事实及约束。
动力学模块负责物理状态演化。
数学求解器仅承担数学求解。
全身协调器唯一决定可执行人体构型。
Bridge负责流转、调用及转换。
WBC及原生IK/FK负责实际执行。
实际人体测量构成后续物理反馈依据。

不得绕过既有控制链。
不得锁死单一IK或FK执行模式。
不得扩张10-B上肢事务业务所有权。
不得重新开启第一项至第六项。
不得将动画表现层纳入第七项。

四个子节点当前状态：

STATICALLY REVIEWED — PASSED。

详细数学合同、源码修改范围及上下游
依赖以ChatGPT逐节点独立审计结果为准。

第七项统一人体动力学已完成四个节点的源码实施及独立静态审查。

7-1复用既有人体质量模型、几何雅可比、质心动量矩阵及浮动基座动量分解，统一整体动量、内部动量、Root速度估计及整体等效角速度的物理表达。

7-2统一当前有效接触来源、接触施力资格及合外力与合外力矩的数学计算入口。无接触情况继续复用既有受力求解器，保留真实非接触外力及重力的物理作用。历史接触记录不因当前物理来源失效而被修改。

7-3人体生产动力学使用Newton–Euler整体动量演化，不再以固定内部构型的刚体姿态积分独立决定人体Root构型。全身协调器复用内部动量分解及现有有限构型求解，唯一决定Root与四肢运动。历史独立刚体数学入口继续保留。

7-4参考构型、协调候选及实际人体反馈共同使用基于双端点质心动量矩阵的梯形区间角动量估计。原有分段惯性、原始区间运动学及端点几何组合动量继续保留。区间平均动量估计不是任意连续运动的精确积分，也不是独立实测瞬时端点动量。

端点估计复用统一数学入口，以实际区间运动量为基础，保留实际与预测之间的差异。动力学预测、原始测量、区间估计及已提交端点估计具有明确物理身份。

尚未确定目标构型的整体动力学预测，不提供缺乏目标构型依据的Root角速度及旋转能量。

完整反馈链继续复用第六项既有逻辑帧准备、共同发布、恢复及提交合同。

第七项未扩张为完整关节力矩级多刚体动力学引擎，未新增碰撞冲量模型，未扩大既有接触类型及摩擦模型的能力范围。

第七项四个节点均已通过独立静态审查，尚未执行统一数学实验、动态测试及Blender运行验收。

> **核验日期**：2026-11-30；**Task 12 / PKG-5** 冻结生产基线：`eee276b39d204ccd46f4c17f37a09ec483bfcbae`，冻结测试基线：`90f4628a0c4212f4bb0468941cdde362cd68bef2`，最终验收证据提交：`e15d342b805ef45e7d54db2edf1c2804973e81a7`（`docs/evidence/12/final_acceptance/`，过程保全 `c9c9a2d7949aee916fa44273399aa6aff937cd54`，收归分支 `task/12` 合并至 `master`）；**Task 7B-1** 专项验收提交：`fcb35bd58eeb4e5300d5f3b28e3615be8cb7c946`（`docs/evidence/7b-1/verification/`）、**Task 7B-2** 专项验收提交：`a92280bbcb2243f0b43edd10b61bbadb39c72869`（`docs/evidence/7b-2/verification/`，保留于 `task/7b-1` → `task/7b-2` → `task/7b-3` → `task/7b-4` 连续子分支，已合入 `master`）；Task 11 历史基线：`added88a7e27eaaa6d1644473d560c5dcf45bc80` / `07aec5d8d35e5d77ff956f160840d1c2491b770e`；Task 10-D 历史基线：`824c52ec73f86aa3d08245a58297118cb4a9f110` / `7f14ff722caecadec555194cc7d08f454c94c6c8`；10-C 历史基线 `f2501ddc7d610d554d1e813b13564ea56ce2b51a`；10-B 历史主干合并 `c45a40cbd8bfffb0447ee73bd18bccff85d6f37e`。 Task 7B-3 专项最终证据：`d9862ada5c392080a03efb38ea7f2e90201580d2`。 冻结执行基线 `a3720711bfdae1e759485c13f4fc3379be951534`；证据提交 `4a2f4a0743803e1cb747f0927b236dd357694c39`、`1cc2a4b18a309723dc5a0cae2a4e981e2e263f82`，证据目录 `docs/evidence/7b-4/final_acceptance/`、`docs/evidence/7b-4/final_acceptance_round2/`。
> **登记口径**：统一历史 Finding **16项**，**16 CLOSED / 0 OPEN**；不增删、不重编号。
> **Task 12 / Task 7B-1 / Task 7B-2 / Task 7B-3 关闭项**：`Task 12-A/B/C/D` `COMPLETED`，**`Task 12-D BUG-01` `CLOSED`**，**`Task 12 / PKG-5` `COMPLETED — OWNER ACCEPTED — MERGED TO MASTER`**；**`Task 7B-1` `COMPLETED — OWNER ACCEPTED — MERGED TO MASTER`**（Blender 5.1.1 T01–T12 `12 PASS / 0 FAIL / 0 SKIP / 0 NOT_RUN`，`rc=0`，`BUG-01 CLOSED`，生产源码零修改）；**`Task 7B-2` `COMPLETED — OWNER ACCEPTED — MERGED TO MASTER`**（Blender 5.1.1 T01–T14 `14 PASS / 0 FAIL / 0 SKIP / 0 NOT_RUN`，`rc=0`，`BUG-01、BUG-02 CLOSED`，证据提交 `a92280bbcb2243f0b43edd10b61bbadb39c72869`，证据目录 `docs/evidence/7b-2/verification/`，已合入 `master`）。`Task 7B-3`：`COMPLETED — OWNER ACCEPTED — MERGED TO MASTER`。Blender 5.1.1 专项 T01–T20 两轮累计 20/20 PASS；第一轮 T01–T15 PASS、T16 FAIL、T17–T20 NOT_RUN，退出码 1；BUG-03 修复后第二轮 T16–T20 全部 PASS，退出码 0；BUG-01、BUG-02、BUG-03 CLOSED；生产源码零修改。第一轮证据提交 `238383869203aaa39218d2695c2592bd80d44a2e`，`docs/evidence/7b-3/verification/`；第二轮证据提交 `d9862ada5c392080a03efb38ea7f2e90201580d2`，`docs/evidence/7b-3/verification_round2/`。 `Task 7B-4`：`COMPLETED — OWNER ACCEPTED — MERGED TO MASTER`。
> **验收事实**：Blender 5.1.1 联合专项 46/46 PASS（7B-1 12/12、7B-2 14/14、7B-3 20/20），独立相关回归 47/47 PASS；四级回归 quick 19/19、physics 27/27、motion 12/12、full 42/42，最终各组 rc=0、FAILED=SKIPPED=NOT_RUN=0。第一轮 physics 因隔离资产遗漏停止，补齐后通过，原始失败证据保留。源训练场 SHA-256 不变；AUTOMATED_PASS 不等于人工视觉验收。Task 7B-3 T01–T20 两轮累计 20/20 PASS；Task 7B-2 T01–T14 `14/14` (`rc=0`)；Task 7B-1 T01–T12 `12/12` (`rc=0`)；Task 12 WBC A01–A20 `20/20`、Bridge B01–B19 `19/19`、C01–C16+10-C Retirement `17/17`、连续生产链 `PASS`、B20 场景重开 `2/2`、历史 WBC `6/6`、10-D T01–T15 `15/15`、Task 11 FootLock `38/38`、09-B `27/27`、地面高度 `20/20`、初始化/重置 `6/6`、历史 Bridge `14/14`、`quick` `19/19`、`physics` `27/27`、`motion` `12/12`、`full` `42/42` 全部 `rc=0`（`FAILED=SKIPPED=NOT_RUN=0`；Task 12 人工视觉验收登记为 `OWNER WAIVED`；B19 保留部分 F-Curve 残余风险记录；10-D 复验 `head` 字段保留旧常量但实际运行于当前仓库）。
> **历史节点记录**：`Task 7B-3`：`COMPLETED — OWNER ACCEPTED — MERGED TO MASTER`（20/20 PASS，`d9862ada`）；`Task 7B-4`：`COMPLETED — OWNER ACCEPTED — MERGED TO MASTER`。Phase 7B 已收归 `master`。`Phase 7C` 五节点划分已获负责人批准。`Task 7C-1`：`SPECIALIZED VERIFIED — OWNER ACCEPTED`，Blender 5.1.1 专项 T01–T12 全部通过（12 PASS / 0 FAIL / 0 ERROR / 0 SKIP / 0 NOT_RUN，退出码 0），冻结生产提交 `9311cfef22ac8c8651d97bcd9d00dca41dbb57fa`，证据提交 `7820fe9aec9d9831ec986ec2e3558777e48c7dc8`，证据目录 `docs/evidence/7c-1/verification/`。缓存导致的证据交付阻塞已完成完整性复核，不登记生产 BUG。`Task 7C-2`：`SPECIALIZED VERIFIED — OWNER ACCEPTED`，Blender 5.1.1 专项 T01–T16 全部通过（16 PASS / 0 FAIL / 0 ERROR / 0 SKIP / 0 NOT_RUN，退出码 0），`BUG-01 CLOSED`。冻结生产提交 `51ea7a61a9e0fe86569649b2bef0da5592e8eefb`，证据提交 `b8564d64f47567084b714ec955cb5e203953b224`，证据目录 `docs/evidence/7c-2/verification/`。有效接触至单边受力约束转换已通过专项验收；有效 GRASP 仍明确拒绝，不宣称已实现双边抓握动力学。`Task 7C-3`：`SPECIALIZED VERIFIED — OWNER ACCEPTED`，Blender 5.1.1 专项 T01–T20 全部通过（20 PASS / 0 FAIL / 0 ERROR / 0 SKIP / 0 NOT_RUN，退出码 0），冻结生产提交 `51aa68f5ad53d09efa202e207509cffe141b7831`，证据提交 `36c816f215d9d2a7f5aa9a8068ea9eb2034d3101`，证据目录 `docs/evidence/7c-3/verification/`。完整 SE(3) 候选运动目标及数学准入合同已通过专项验收。7C-1 至7C-3累计专项48/48 PASS。`Task 7C-4`：`COMPLETED — OWNER ACCEPTED`，冻结生产提交 `0082b3d775cb14b61d724432a71c98f3c02a2f16`，专项 T01–T30 全部通过（30/30 PASS），FIX-1 BUG-01、BUG-02、BUG-03 CLOSED。完整Root四元数姿态、ROOT_LOCAL三维映射、真实接触几何、白盒无摩擦单边接触、唯一生产链动力学接入及实际人体反馈均已通过验收。`Task 7C-5`：`COMPLETED — OWNER ACCEPTED`。Blender 5.1.1（Build Hash `b70da489d7f4`）全部 G01–G23 最终通过：7C联合专项78/78，7B联合专项46/46，独立历史合同47/47，FootLock 38/38，WBC 20/20，Bridge 19/19，遥测所有权17/17，连续动作3/3，独立进程重开2/2；四级统一回归 quick 19/19、physics 27/27、motion 12/12、full 42/42。专项及独立历史合同合计270项，四级回归100套次，分别统计；最终全部必要测试通过，FAIL/ERROR/SKIP/NOT_RUN均为0。第一轮T05测试初始条件BUG-01 CLOSED；第二轮G19启动封装错误已纠正，不登记生产BUG。三轮原始证据完整保留，目录 `docs/evidence/7c-5/final_acceptance/`、`docs/evidence/7c-5/final_acceptance_round2/`、`docs/evidence/7c-5/final_acceptance_round3/`；证据提交 `46f12fd30f10132b03648c7c91d38b99f6bfe982`、`4e18b0adb27f201886e8c55d40e09af8f03a383d`、`6d60bd58089598771a53fb59068ce5c0e3c6d12e`。原始404份output资产及训练场SHA-256保持不变。Phase 7C五节点全部完成并获负责人批准收归master，实际收归状态以Git引用核验为准。Phase 7D多关节动态协调已完成阶段级独立架构审计，五节点划分获项目负责人批准。7D-1负责广义姿态与真实关节空间数据合同；7D-2负责关节至分段运动及全身CoM微分映射；7D-3负责关节动量映射与整体/内部运动分解；7D-4负责约束下多关节协调及唯一生产链接入；7D-5负责真实连续动态协调及独立Blender场景验收。优先复用现有骨架、质量模型、运动学、惯性、ROM、IK/FK、Bridge、WBC及动力学求解器，仅对经独立审计确认的必要能力缺口进行最小补充。7D-1至7D-4逐节点实施并接受静态审查，不逐节点执行专项测试；全部专项脚本及7D-5验收脚本准备完成并经静态审查后，集中执行7D-1至7D-4专项、独立外部测试、对抗测试及四级统一回归。7D-5真实场景验证单独启动Blender执行，不纳入四级统一回归，不重复计数。Task 7D-1已完成实施及独立静态审查，冻结提交71e5e9ad29b6e6e08be42478bc9682214dc34a64，BUG-01代码修复完成，18项专项测试待最终集中执行。Task 7D-2已完成实施及独立静态审查，冻结提交4260a7cfdd405c7a13c76a9377dc25ea92124b31，BUG-01代码修复完成，12项专项测试待最终集中执行。Task 7D-3已完成实施及独立静态审查，冻结提交f2a6d86e4bc1be2c5ae578f288ab0cd1c08b2464，12项专项测试待最终集中执行。历史状态记录：7D-4 当时处于收尾阶段，控制权依赖审计中。7D-5 为 `FROZEN`，尚未正式进入。数学对照实验当时暂停，此前有限人体迭代修正 TASK 已撤销，当时未授权任何 BUG 代码修复。AUTOMATED_PASS不等于人工视觉验收；不得宣称完整多关节动力学、双边抓握动力学、摩擦动力学或连续跑酷已经实现。
> **独立问题域**：10-B 的 `CORE_REPAIR_LEDGER.md` 21项冻结记录与 12 项架构合同定义保持原定义，不混入 16 项历史 Finding 编号。

---

## 7D-4 收尾控制权问题登记

历史状态记录：7D-4 当时处于收尾阶段，控制权依赖审计中。7D-5 为 `FROZEN`，尚未正式进入。数学对照实验当时暂停，此前有限人体迭代修正 TASK 已撤销，当时未授权任何 BUG 代码修复。

历史状态核对基线为 `task/7d-5` 的 `a8f4d837ac85d4f573354e5446159aa6118a76e2`。历史分支名称及证据目录不代表节点准入。

本区编号均属于 7D-4 收尾控制权审计问题域，不并入历史 16 项 Finding，不覆盖历史任务的同名 BUG，历史冻结账本不变。六项问题分别登记，未合并为单一修复任务。

### BUG-01 有限人体二次构型修改

- 位置：`src/motion/kinematic_bridge.py:1537–1610`。
- 现象：全身主要约束求解后重新修改大腿、胫骨及足骨世界矩阵与局部旋转。
- 状态：`OPEN`，已静态确认。

### BUG-02 末端运动目标来源冲突

- 位置：`src/motion/kinematic_bridge.py:1618–1665`。
- 现象：协调候选与规划末端目标并存，弯曲平面根据规划目标再次调整。
- 状态：`OPEN`，依赖关系待审计。

### BUG-03 腿部 IK 独立目标投影

- 位置：`src/rig/ik.py:780–972`。
- 现象：独立修改脚踝目标的可达距离及高度。
- 状态：`OPEN`，条件触发路径待审计。

### BUG-04 上肢 IK 独立目标及预弯修改

- 位置：`src/scene_transaction_integrity/layer4/hand_target.py:112–122、171`、`src/scene_transaction_integrity/layer4/armature_ops.py:20–38`。
- 现象：手腕可达性投影及固定关节预弯。
- 状态：`OPEN`，条件触发路径待审计。

### BUG-05 WBC 执行后 ROM 独立截断

- 位置：`src/motion/whole_body_controller.py:945–948`。
- 现象：可选 ROM 截断能够二次修改人体姿态。
- 状态：`OPEN`，条件触发路径待审计。

### BUG-06 历史初始化及支撑控制路径

- 位置：`src/rig/ik.py:113–134、243`、`src/rig/foot_contact.py:476–498`。
- 现象：固定预弯、固定脚踝及默认 Pole。
- 状态：`OPEN`，初始化与正式执行边界待审计。

上一轮历史数学对照实验证据提交为 `a8f4d837ac85d4f573354e5446159aa6118a76e2`。A 组完成 29/1440 个区间，第 31 帧 ROM 失败。B 组完成 25/1440 个区间，第 27 帧角动量跟踪失败。共同 25 个区间内，角动量误差模长 RMS 为 A 组 0.591681 kg·m²/s、B 组 0.091596 kg·m²/s。两组均未完成 60 秒实验，该历史轮次未取得数学验收通过结论。

后续审计按下列顺序登记。本顺序不授权实施。

1. 运动规划与参考状态。
2. 外界接触、动力学及人体数学约束输入。
3. 全身协调器内部求解。
4. 有限人体表达及控制指令转换。
5. WBC 调度与 ROM 职责。
6. 双腿及双臂 IK/FK 执行。
7. 实际人体状态测量及反馈。

---

## 2026-12-01：全身统一闭环一致性审计记录

以下记录为系统架构偏离及未证实的一致性关系。现有问题编号与修复授权维持原登记，全仓库审计尚未完成。以下源码位置以冻结 HEAD `b523f2bc4d3136c99dc61224790f215a5fcd8d27` 为准。

### 1. 多套生产运动生成路径

kinematic_bridge.py:
1747–1774
1995–2010
2080–2181
2216–2273

存在早期运动学、整体刚体动力学、
全身有限构型协调及无协调结果时的备用路径。

统一构型与执行语义，不意味着所有动作
必须强制启用同一种动力学计算模式。

### 2. 动作模块自行创建执行器

framework.py:1033–1040、1810–1834
run_cycle.py:105–112
sprint_start.py:148–155
sprint_brake.py:120–127
terrain_walk.py:966–973
walk_cycle.py:99
forward_walk.py:129
start_stop_walk.py:325

存在缺少运行上下文时自行创建默认执行器的路径。

正式生产连续运动必须由唯一运行上下文
持有执行器及真实状态历史。

独立原型、初始化及正式生产路径仍须分类审计，
不得直接认定全部独立入口均为违法旁路。

### 3. 人体关节约束不一致

joint_limits.py:819–875
rig/ik.py:178–184
kinematic_bridge.py:1310–1328

膝关节 ROM 范围为 -145° 至 +2°。
原生 IK 范围为 -155° 至 0°。
Bridge 另外拒绝正向膝关节角度。

上肢：

joint_limits.py:715、779
scene_transaction_integrity/layer4/setup.py:148–153

肘关节解剖允许自由度与原生 IK
独立控制轴存在差异。

应统一解剖模型与执行器能力合同。

本轮不得修改或确定新的关节数值。

### 4. 人体构型、微分与实际执行映射

rig/ik.py:206–217
joint_limits.py:588–607
body_kinematics.py:403–421、1272–1319
kinematic_bridge.py:1287–1458、1628–1630

实际足部不继承父骨旋转，
存在 WORLD → LOCAL COPY_ROTATION。

有限候选重建采用普通父子矩阵传播。

相对人体几何坐标可以合法描述此关系，
但有限构型、Jacobian 与原生执行映射的
数学等价性尚未证明。

有限构型初始化在重新编码后失败已经确认。

具体拒绝条件及关节根因尚未确认。

### 5. 质量、惯性及动量入口

body_inertia.py:637、804、921、1254
rigid_link.py:261
kinematic_bridge.py:1948–1994

存在实际惯性、快照惯性及多种质量模型配置入口。

已有部分质量一致性检查。

是否存在重复数学实现或实际参数不一致，
尚须逐公式核对。

不得因存在多个接口直接认定为重复物理模型。

### 6. 整体刚体与多关节人体动力学不一致风险

forward_dynamics.py:485–487、847–965
closed_loop_dynamics.py:532–554
body_inertia.py:1254

整体等效角速度 I^-1 H 用于整体朝向预测及控制。

不得直接等同实际人体 Root 角速度。

应统一整体/内部运动分解、
动力学预测与全身协调接口。

### 7. 初始化与连续帧构型生成路径不一致

kinematic_bridge.py:
2057–2181
2216–2296

whole_body_controller.py:827–865

初始化没有 coordination_evidence，
不会使用后续连续帧的同一协调 IK 初值路径。

单腿支撑实验在首帧失败。

不同构型生成路径已经确认，
但其是否为该失败的唯一直接根因尚未确认。

### 8. 接触与执行指令生命周期

kinematic_bridge.py:
2031–2055
2216–2273
2594–2744
2780–2948

rig/foot_contact.py:
72–149
251–301

目前已有足底接触锚点与踝部执行目标分离实现。

仍需核对接触建立、维持、解除、
锚点解析、Pole 来源及唯一状态所有权。

不得把旧版本已经改变的独立踝部投影路径
直接描述为当前版本仍原样存在。

### 9. 时间与反馈语义

kinematic_bridge.py:3106–3186、3298–3300
body_kinematics.py:731–839

实际区间测量和预测修正端点估计同时存在。

须明确两者来源、误差定义与时间语义。

端点估计不得冒充直接测量。

### 10. 完整逻辑帧提交边界

whole_body_controller.py:602–681
kinematic_bridge.py:2311–2345、2359–2522

WBC 事务提交后仍存在关键帧、
Tracker 和 Bridge 状态发布操作。

失败后的动力学重新初始化要求
不等于完整逻辑帧原子提交已经实现。

统一事务覆盖及逻辑提交边界尚待审定。

### 11. 场景装配及原型入口

playground_character_assembly.py:
380–437
808–876
1216–1309
1375–1465

run_unified_motion_pipeline.py:117

存在直接解锁、独立 WBC 验证及默认 Planner 入口。

必须区分合法初始化、隔离验证、
历史原型与正式生产旁路。

不得未经审计删除历史入口。

### 最新 A/B 实验证据

最新四场景 A/B 证据见 `docs/evidence/7d-4/math_comparison/comparison.json`。A 组冻结 SHA 为 `1f48ca39c2d293da9c927782e682e02fa0ed52d2`，B 组交付 SHA 为 `b523f2bc4d3136c99dc61224790f215a5fcd8d27`，B 组源码清单 SHA-256 为 `a03d66196489c4311bd8c3853362012066b502e5051da68ee94fa1f404ecdb36`。实验使用 Blender 5.1.1、24 FPS。成功提交帧为下蹲 A 1/481、B 3/481，重心转移 A 1/481、B 3/481，单腿支撑 A 0/481、B 0/481，腾空 A 1/13、B 9/13。四场景均未完成预定时长，没有共同有效非零时间区间，没有 A/B 误差改善比例或数学验收通过结论。

B 组下蹲、重心转移及腾空在 `kinematic_bridge.py:1462` 有限初始化阶段失败，均未进入后续有限构型迭代。具体拒绝条件和关节根因尚未确认。单腿支撑两组均在第 1 帧 WBC 反馈准备阶段失败。右足请求距离 0.760 m，处于 0.160–0.820 m 的允许范围内，实际距离为 0.820 m，末端跟踪误差 60 mm，允许误差 5 mm。原生 IK 的确切根因尚未确认。

冻结版本已枚举 2762 条目录树条目，其中 tests Python 文件 89 个。核心生产调用链已经静态核对。全仓库逐文件审计、全部原型入口、全部测试覆盖与数学等价性证明尚未完成。

### 历史审计方向

后续必须按完整生命周期，
逐一追踪全仓库全部模块的：

- 上游输入；
- 下游消费者；
- 状态读写权；
- 人体数学定义；
- 关节及执行器模型；
- 时间语义；
- 坐标转换；
- 接触及外力语义；
- 实际执行映射；
- 生命周期；
- 备用路径；
- 重复实现；
- 提交及恢复边界。

目标是将不一致的上下游及重复生产实现
统一收归已有权威模块。

不能继续按单独报错发补丁。

上述内容仅确定审计方向，
不授权 Codex 开展该审计，
不授权任何生产代码修改。

## 1. 审计缺陷与问题汇总看板 (Dashboard)

| 指标 | 当前事实 | 说明 |
|---|---|---|
| 统一历史 Finding | **16** | 永久保留原16个ID |
| 已关闭 | **16** | 原14项历史闭环继续有效，Task 11 正式关闭 `FIND-R3-03`、`FIND-R3-04` |
| 当前 OPEN | **0** | **16 CLOSED / 0 OPEN** |
| 历史已确认缺陷 | **3项已修复** | `FIND-R2-01/02/07` |
| 历史接口合同缺口 | **13项已修复/关闭** | 含 `FIND-R3-03`（Task 11-A）、`FIND-R3-04`（Task 11-B） |
| 09-B-4 | `ACCEPTED — VERIFIED` | 不得重新打开 |
| Task 10（整体） | `COMPLETED — OWNER ACCEPTED — MERGED TO MASTER` | 10-A / 10-B / 10-C / 10-D 全部完成 |
| Task 11（`11-A` + `11-B`） | `COMPLETED — OWNER ACCEPTED — MERGED TO MASTER` | 正式关闭 `FIND-R3-03`、`FIND-R3-04`；证据 `docs/evidence/11/unified_verification/` |
| **Task 12 / PKG-5（含 BUG-01）** | **`COMPLETED — OWNER ACCEPTED — MERGED TO MASTER`** | `12-A/B/C/D COMPLETED`、`12-D BUG-01 CLOSED`；证据 `docs/evidence/12/final_acceptance/`（`eee276b39d` / `90f4628a0c` / `e15d342b80`） |
| **Task 7B-1** | **`COMPLETED — OWNER ACCEPTED — MERGED TO MASTER`** | Blender 5.1.1 T01–T12 `12/12 PASS`（`rc=0`, `BUG-01 CLOSED`, 生产源码零修改）；证据 `docs/evidence/7b-1/verification/`（`fcb35bd5`）；**已合入 `master`** |
| **Task 7B-2** | **`COMPLETED — OWNER ACCEPTED — MERGED TO MASTER`** | Blender 5.1.1 T01–T14 `14/14 PASS`（`14 PASS / 0 FAIL / 0 SKIP / 0 NOT_RUN`，`rc=0`, `BUG-01、BUG-02 CLOSED`）；证据 `docs/evidence/7b-2/verification/`（`a92280bb`）；**已合入 `master`** |
| **Task 7B-3** | **`COMPLETED — OWNER ACCEPTED — MERGED TO MASTER`** | Blender 5.1.1 专项 T01–T20 两轮累计 20/20 PASS；第一轮 T01–T15 PASS、T16 FAIL、T17–T20 NOT_RUN，退出码 1；BUG-03 修复后第二轮 T16–T20 全部 PASS，退出码 0；BUG-01、BUG-02、BUG-03 CLOSED；生产源码零修改。第一轮证据提交 `238383869203aaa39218d2695c2592bd80d44a2e`，`docs/evidence/7b-3/verification/`；第二轮证据提交 `d9862ada5c392080a03efb38ea7f2e90201580d2`，`docs/evidence/7b-3/verification_round2/`。 |
| **Task 7B-4** | **`COMPLETED — OWNER ACCEPTED — MERGED TO MASTER`** | Blender 5.1.1 联合专项 46/46 PASS（7B-1 12/12、7B-2 14/14、7B-3 20/20），独立相关回归 47/47 PASS；四级回归 quick 19/19、physics 27/27、motion 12/12、full 42/42，最终各组 rc=0、FAILED=SKIPPED=NOT_RUN=0。第一轮 physics 因隔离资产遗漏停止，补齐后通过，原始失败证据保留。源训练场 SHA-256 不变；AUTOMATED_PASS 不等于人工视觉验收。冻结执行基线 `a3720711bfdae1e759485c13f4fc3379be951534`；证据提交 `4a2f4a0743803e1cb747f0927b236dd357694c39`、`1cc2a4b18a309723dc5a0cae2a4e981e2e263f82`，证据目录 `docs/evidence/7b-4/final_acceptance/`、`docs/evidence/7b-4/final_acceptance_round2/`。 |
| Phase 7C | `COMPLETED — OWNER ACCEPTED` | 7C-1：实际人体状态至动力学状态转换；7C-2：有效接触至受力约束转换；7C-3：动力学结果至运动目标转换；7C-4：唯一生产链与统一帧提交合流；7C-5：连续反馈闭环验证及联合回归。`Phase 7C` 五节点划分已获负责人批准。`Task 7C-1`：`SPECIALIZED VERIFIED — OWNER ACCEPTED`，Blender 5.1.1 专项 T01–T12 全部通过（12 PASS / 0 FAIL / 0 ERROR / 0 SKIP / 0 NOT_RUN，退出码 0），冻结生产提交 `9311cfef22ac8c8651d97bcd9d00dca41dbb57fa`，证据提交 `7820fe9aec9d9831ec986ec2e3558777e48c7dc8`，证据目录 `docs/evidence/7c-1/verification/`。缓存导致的证据交付阻塞已完成完整性复核，不登记生产 BUG。`Task 7C-2`：`SPECIALIZED VERIFIED — OWNER ACCEPTED`，Blender 5.1.1 专项 T01–T16 全部通过（16 PASS / 0 FAIL / 0 ERROR / 0 SKIP / 0 NOT_RUN，退出码 0），`BUG-01 CLOSED`。冻结生产提交 `51ea7a61a9e0fe86569649b2bef0da5592e8eefb`，证据提交 `b8564d64f47567084b714ec955cb5e203953b224`，证据目录 `docs/evidence/7c-2/verification/`。有效接触至单边受力约束转换已通过专项验收；有效 GRASP 仍明确拒绝，不宣称已实现双边抓握动力学。`Task 7C-3`：`SPECIALIZED VERIFIED — OWNER ACCEPTED`，Blender 5.1.1 专项 T01–T20 全部通过（20 PASS / 0 FAIL / 0 ERROR / 0 SKIP / 0 NOT_RUN，退出码 0），冻结生产提交 `51aa68f5ad53d09efa202e207509cffe141b7831`，证据提交 `36c816f215d9d2a7f5aa9a8068ea9eb2034d3101`，证据目录 `docs/evidence/7c-3/verification/`。完整 SE(3) 候选运动目标及数学准入合同已通过专项验收。7C-1 至7C-3累计专项48/48 PASS。`Task 7C-4`：`COMPLETED — OWNER ACCEPTED`，冻结生产提交 `0082b3d775cb14b61d724432a71c98f3c02a2f16`，专项 T01–T30 全部通过（30/30 PASS），FIX-1 BUG-01、BUG-02、BUG-03 CLOSED。完整Root四元数姿态、ROOT_LOCAL三维映射、真实接触几何、白盒无摩擦单边接触、唯一生产链动力学接入及实际人体反馈均已通过验收。`Task 7C-5`：`COMPLETED — OWNER ACCEPTED`。Blender 5.1.1（Build Hash `b70da489d7f4`）全部 G01–G23 最终通过：7C联合专项78/78，7B联合专项46/46，独立历史合同47/47，FootLock 38/38，WBC 20/20，Bridge 19/19，遥测所有权17/17，连续动作3/3，独立进程重开2/2；四级统一回归 quick 19/19、physics 27/27、motion 12/12、full 42/42。专项及独立历史合同合计270项，四级回归100套次，分别统计；最终全部必要测试通过，FAIL/ERROR/SKIP/NOT_RUN均为0。第一轮T05测试初始条件BUG-01 CLOSED；第二轮G19启动封装错误已纠正，不登记生产BUG。三轮原始证据完整保留，目录 `docs/evidence/7c-5/final_acceptance/`、`docs/evidence/7c-5/final_acceptance_round2/`、`docs/evidence/7c-5/final_acceptance_round3/`；证据提交 `46f12fd30f10132b03648c7c91d38b99f6bfe982`、`4e18b0adb27f201886e8c55d40e09af8f03a383d`、`6d60bd58089598771a53fb59068ce5c0e3c6d12e`。原始404份output资产及训练场SHA-256保持不变。Phase 7C五节点全部完成并获负责人批准收归master，实际收归状态以Git引用核验为准。Phase 7D多关节动态协调已完成阶段级独立架构审计，五节点划分获项目负责人批准。7D-1负责广义姿态与真实关节空间数据合同；7D-2负责关节至分段运动及全身CoM微分映射；7D-3负责关节动量映射与整体/内部运动分解；7D-4负责约束下多关节协调及唯一生产链接入；7D-5负责真实连续动态协调及独立Blender场景验收。优先复用现有骨架、质量模型、运动学、惯性、ROM、IK/FK、Bridge、WBC及动力学求解器，仅对经独立审计确认的必要能力缺口进行最小补充。7D-1至7D-4逐节点实施并接受静态审查，不逐节点执行专项测试；全部专项脚本及7D-5验收脚本准备完成并经静态审查后，集中执行7D-1至7D-4专项、独立外部测试、对抗测试及四级统一回归。7D-5真实场景验证单独启动Blender执行，不纳入四级统一回归，不重复计数。Task 7D-1已完成实施及独立静态审查，冻结提交71e5e9ad29b6e6e08be42478bc9682214dc34a64，BUG-01代码修复完成，18项专项测试待最终集中执行。Task 7D-2已完成实施及独立静态审查，冻结提交4260a7cfdd405c7a13c76a9377dc25ea92124b31，BUG-01代码修复完成，12项专项测试待最终集中执行。Task 7D-3已完成实施及独立静态审查，冻结提交f2a6d86e4bc1be2c5ae578f288ab0cd1c08b2464，12项专项测试待最终集中执行。历史状态记录：7D-4 当时处于收尾阶段，控制权依赖审计中。7D-5 为 `FROZEN`，尚未正式进入。数学对照实验当时暂停，此前有限人体迭代修正 TASK 已撤销，当时未授权任何 BUG 代码修复。AUTOMATED_PASS不等于人工视觉验收；不得宣称完整多关节动力学、双边抓握动力学、摩擦动力学或连续跑酷已经实现。 |

---

## 2. 问题统一登记总表 (Master Register Table)

| Finding ID | 对应历史编号 | 源码文件 | 类 / 函数 | 源码行号 (核准) | 影响类别 | 证据等级 | 阻碍后续开发 | 负责模块 |
| :--- | :--- | :--- | :--- | :--- | :--- | :---: | :---: | :--- |
| **FIND-R2-01** | - | `src/motion/kinematic_bridge.py` | `KinematicBridgeExecutor.execute_frame()` | Line 512 | CONFIRMED_DEFECT (FIXED) | `STATIC_CONFIRMED` | **NO (RESOLVED)** | `kinematic_bridge.py` |
| **FIND-R2-02** | FIND-T01-02 | `src/motion/terrain_walk.py` | `TerrainWalkAction.execute()` | Lines 1100–1138 | CONFIRMED_DEFECT (FIXED) | `STATIC_CONFIRMED` | **NO (RESOLVED)** | `terrain_walk.py` |
| **FIND-R2-03** | FIND-T01-01 | `src/motion/terrain_walk.py` | `TerrainWalkAction.execute()` | Lines 1080–1145 | CONTRACT_GAP (FIXED) | `STATIC_CONFIRMED` | **NO (RESOLVED)** | `terrain_walk.py` |
| **FIND-R2-04** | FIND-T01-03 | `src/motion/framework.py` | `ActionExecutionResult` / `MotionPlanner` | Lines 455–486 / 1045–1120 | CONTRACT_GAP (FIXED) | `STATIC_CONFIRMED` | **NO (RESOLVED)** | `framework.py` |
| **FIND-R2-05** | - | `src/motion/contact_model.py` | `ContactRecord` / `MultiContactState` | Lines 164–220 / 312–430 | CONTRACT_GAP (FIXED) | `STATIC_CONFIRMED` | **NO (RESOLVED)** | `contact_model.py` |
| **FIND-R2-06** | FIND-T01-05 | `src/motion/terrain_walk.py` | `plan_terrain_footsteps` vs `build_terrain_step_schedule` | Lines 287–447 | CONTRACT_GAP (FIXED) | `STATIC_CONFIRMED` | **NO (RESOLVED)** | `terrain_walk.py` |
| **FIND-R2-07** | FIND-T01-04 | `src/motion/terrain_walk.py` | `_adjust_footfall_for_seams_and_edges()` | Lines 219–285 | CONFIRMED_DEFECT (FIXED) | `STATIC_CONFIRMED` | **NO (RESOLVED)** | `terrain_walk.py` |
| **FIND-T01-06** | - | `src/motion/terrain_walk.py` | `TerrainWalkAction.estimate_duration_frames()` | Lines 654–681 | CONTRACT_GAP (FIXED) | `STATIC_CONFIRMED` | **NO (RESOLVED)** | `terrain_walk.py` |
| **FIND-T01-07** | - | `src/motion/terrain_walk.py` | `plan_terrain_footsteps()` | Lines 450–512 | CONTRACT_GAP (FIXED) | `STATIC_CONFIRMED` | **NO (RESOLVED)** | `terrain_walk.py` |
| **FIND-T01-08** | - | `src/motion/terrain_walk.py` | `TerrainWalkAction.execute()` | Lines 920–930 | CONTRACT_GAP (FIXED) | `STATIC_CONFIRMED` | **NO (RESOLVED)** | `terrain_walk.py` |
| **FIND-R3-01** | - | `src/rig/foot_contact.py` / `src/rig/ik.py` | `unlock_foot_contact()` / `setup_leg_ik()` / `reset_leg_ik()` / `set_foot_ik_target()` | `foot_contact.py:151–238`; `ik.py:116–262, 333–600, 601–984` | CONTRACT_GAP (RESOLVED) | `STATIC_CONFIRMED` | **NO (RESOLVED)** | `foot_contact.py` / `ik.py`（原 09-B 修复与 09-B-4 状态完整性、解锁事务和数学边界补强均已完成；27/27 专项测试通过；证据见 `docs/evidence/PKG5_09B4/`） |
| **FIND-R3-02** | - | `src/rig/ik.py` | `set_foot_ik_target()` | Lines 334–346 | CONTRACT_GAP (FIXED) | `STATIC_CONFIRMED` | **NO (RESOLVED)** | `ik.py` |
| **FIND-R3-03** | - | `src/rig/foot_contact.py` / `src/rig/ik.py` | `FOOT_LOCK_METADATA_KEYS` / `lock_foot_contact()` / `unlock_foot_contact()` / `setup_leg_ik()` / `reset_leg_ik()` / `_snapshot_leg_rig_state()` / `_rollback_leg_rig_state()` | `foot_contact.py:144-224`; `ik.py:40-48, 182-188, 272-278, 394-572` | CONTRACT_GAP (FIXED) | `VERIFIED` | **NO (CLOSED — Task 11-A)** | `foot_contact.py` / `ik.py` |
| **FIND-R3-04** | - | `src/rig/foot_contact.py` / `src/rig/ik.py` / `src/scene/playground_character_assembly.py` | `get_leg_ik_state()` / `get_foot_support_state()` / `evaluate_foot_support()` / `unlock_foot_contact()` | `ik.py:301-314`; `foot_contact.py:250-471`; `playground_character_assembly.py:726-730` | CONTRACT_GAP (FIXED) | `VERIFIED` | **NO (CLOSED — Task 11-B)** | `foot_contact.py` / `ik.py` / `playground_character_assembly.py` |
| **FIND-R4-01** | - | `src/scene/playground_terrain_traversal.py` | `generate_dynamics_playground_environment_gate01_u3_blend()` | Lines 633–640, 689, 704 | CONTRACT_GAP (FIXED) | `STATIC_CONFIRMED` | **NO (RESOLVED)** | `playground_terrain_traversal.py` |
| **FIND-R4-02** | - | `src/scene/environment_query.py` / `src/scene/blender_mesh_query_adapter.py` | `ground_height_at()` / `surface_normal_at()` / `query_ground_support_at()` | `eq:402, 588–593, 610–615` / `bmqa:885–892` | CONTRACT_GAP (FIXED) | `STATIC_CONFIRMED` | **NO (RESOLVED)** | `environment_query.py` / `blender_mesh_query_adapter.py` |

---

## 3. 已确认缺陷详情 (Confirmed Defects)

### FIND-R2-01: Bridge 引用不存在的非法枚举成员 `ContactLifecycle.TOUCHDOWN`
* **Source File**: `src/motion/kinematic_bridge.py`
* **Class / Function**: `KinematicBridgeExecutor.execute_frame()`
* **Exact Line Range**: Line 512
* **Evidence Grade**: `STATIC_CONFIRMED`
* **Trigger Condition**: 任何规划的手部目标启用接触意图（`ht.enabled=True`, `ht.contact_intent=True`, `not ht.is_locked`），且手部到接触面距离 $> 0.015$m。
* **Actual Behavior**: 试图访问 `ContactLifecycle.TOUCHDOWN`，引发 `AttributeError: type object 'ContactLifecycle' has no attribute 'TOUCHDOWN'` 致命崩溃。
* **Expected Contract**: `ContactLifecycle` 枚举（`contact_model.py:53–59`）仅定义了 `CANDIDATE`, `ESTABLISHED`, `RELEASED`, `BROKEN`。接触意图初期应标定为 `ContactLifecycle.CANDIDATE`。
* **Evidence**:
  ```python
  # src/motion/kinematic_bridge.py:512
  "lifecycle": ContactLifecycle.ESTABLISHED if dist <= 0.015 else ContactLifecycle.TOUCHDOWN,
  ```
* **Responsible Module**: `src/motion/kinematic_bridge.py`
* **Downstream Impact**: 一旦开启上肢环境接触或支撑攀爬（Phase 7B 核心目标），主执行链立即崩溃。
* **Classification**: `CONFIRMED_DEFECT (RESOLVED)`
* **Blocks Further Development**: `NO (RESOLVED)`
* **Repair Status**: `FIXED / VERIFIED`
* **Suggested Repair Boundary**: 将 `kinematic_bridge.py:512` 的 `ContactLifecycle.TOUCHDOWN` 修正为 `ContactLifecycle.CANDIDATE`，并在单元测试中补全手部接触生命周期流转。
* **修复前复现与验证**: 运行 `tests/test_find_r2_01_hand_contact_lifecycle.py`，在旧代码下真实触发 `AttributeError: type object 'ContactLifecycle' has no attribute 'TOUCHDOWN'`（退出码 1）；
* **修复后检验**: 将第 512 行修正为 `ContactLifecycle.CANDIDATE` 后，针对性测试 4 条路径（Case A/B/C/D）4/4 全绿通过，多接触状态与支撑类型经核对完全符合物理设计合同；
* **回归检验**: 分层回归套件全绿（Quick 18/18, Physics 21/21, Motion 11/11, Full 35/35），文档门禁 0 错误。

---

### FIND-R2-02 (对应历史 FIND-T01-02): `TerrainWalkAction` 强制覆盖 `MotionState.contacts`
* **Source File**: `src/motion/terrain_walk.py`
* **Class / Function**: `TerrainWalkAction.execute()`
* **Exact Line Range**: Lines 1100–1138 (覆写点: Line 1138)
* **Evidence Grade**: `STATIC_CONFIRMED`
* **Trigger Condition**: 正常运行 `TerrainWalkAction.execute()` 的每一帧。
* **Actual Behavior**:
  ```python
  # src/motion/terrain_walk.py:1138
  ms = ms.clone_with(contacts=c_dict, mode=mode)
  ```
  Action 内部基于规划意图自行构造仅含 `foot_L` 与 `foot_R` 的字典 `c_dict`，并调用 `clone_with(contacts=c_dict)`，直接覆盖掉此前由 Bridge Phase 6 通过 `enrich_motion_state_with_contacts()` (L668) 注入的真实物理接触记录。
* **核实与证据区分 (R2-CLOSE-05)**:
  * **已确认事实**：`ms.contacts` 确实被 `c_dict` 覆写（`STATIC_CONFIRMED`）。
  * **实际字段影响**：
    1. 遗漏上肢：`c_dict` 仅硬编码构造左右脚，如果 Bridge/ContactModel 产生了手部接触（`hand_L`/`hand_R`），在进入 `ms.contacts` 时会被销毁；
    2. 坐标差异：`c_dict` 中的 `contact_world_xyz` 存入的是规划落点 `last_known_xyz`，而非由真实 Mesh 射线相交解算出的真实接触点 Point B；
    3. 法线差异：`surface_normal` 存入的是规划预期的目标法线，而非足底实际受力点法线；
    4. 状态锁定：`is_locked` 直接跟随规划布尔值，忽略了 Bridge 判定的 `BROKEN` 状态。
  * **仍被妥善保存的数据**：
    1. `ms.params` 中的 `support_type`、`supporting_limbs`、`active_contact_count`、`support_polygon_2d` 未被覆盖，依然完整保留；
    2. `bridge_res.multi_contact` 与 `bridge_executor.last_multi_contact` 保持完整对象，未被破坏。
  * **下游影响与复现性**：在当前双脚平地与地形测试中，未引发运行时崩溃（因为现有验证脚本多直接读取 WBC 或 Bridge 遥测），但在进入 Phase 7B 激活上肢接触或依赖 `MotionState.contacts` 做动力学解算时将产生严重数据失真。
* **Expected Contract**:
  1. `ms.contacts` 必须保留物理测量接触状态（Point B 接触坐标、法线、间隙、穿透量）；
  2. 若 Bridge 判定某脚几何约束失败（如落在悬崖外 `BROKEN`），Action 不得将其强行置为 `is_locked=True` 的稳定支撑；
  3. Action 不得擅自擦除上肢（如 `hand_L` / `hand_R`）可能存在的接触记录。
* **Evidence**:
  在 `kinematic_bridge.py:668`，Bridge 已经完成了 `ms = enrich_motion_state_with_contacts(ms, multi_contact)`。`terrain_walk.py:1138` 无条件将 `ms.contacts` 覆盖为由 `last_known_xyz` 拼凑的简化字典。
* **Responsible Module**: `src/motion/terrain_walk.py`
* **Downstream Impact**: 物理遥测与动力学计算无法获取真实法线与滑动状态；手部接触在进入 MotionState 时被完全销毁；下游模块读取到虚假接触锁定。
* **Classification**: `CONFIRMED_DEFECT`
* **Blocks Further Development**: `YES`
* **Repair Status**: `FIXED / VERIFIED (tests/test_find_r2_02_contact_state_ownership.py 5/5 PASS)`
* **Suggested Repair Boundary**: 移除 `terrain_walk.py:1138` 中对 `contacts=c_dict` 的覆盖，仅保留 `ms = ms.clone_with(mode=mode, params=ms_params)`，对必须保留的规划步态相位通过 `params` 传递。

---

### FIND-R2-07 (对应历史 FIND-T01-04): 边缘与接缝横向探测位置偏置缺陷
* **Source File**: `src/motion/terrain_walk.py`
* **Class / Function**: `plan_terrain_footsteps()`
* **Exact Line Range**: Lines 310–312
* **Evidence Grade**: `STATIC_CONFIRMED`
* **Trigger Condition**: 在具有横向凹凸、边缘或接缝的地形上行走。
* **Actual Behavior**:
  调用 `_adjust_footfall_for_seams_and_edges(environment, corridor_x, curr_lead_y, y0, y_tgt)` 时，传入的是走廊中心线坐标 `corridor_x`（通常为 $0.0$），而不是摆动脚真实的横向落点位置 `sw_x`（左右脚偏移通常为 $\pm 0.13$m）。
* **Expected Contract**: 边缘与接缝探测必须以真实预计着地点 `(sw_x, forward_y)` 为中心进行射线与梯度检测。
* **Evidence**: `terrain_walk.py:310–312` 实参为 `corridor_x`，导致系统始终在身体正中线检测地形边缘，无法感知位于身体侧面 $\pm 13$cm 处踩在台阶边缘的情况。
* **Responsible Module**: `src/motion/terrain_walk.py`
* **Downstream Impact**: 脚部落在台阶或接缝边缘时未触发避障微调，容易出现脚底悬空或踩入接缝。
* **Classification**: `CONFIRMED_DEFECT (RESOLVED)`
* **Blocks Further Development**: `NO (RESOLVED)`
* **Repair Status**: `FIXED / VERIFIED`
* **Fix & Verification Summary**: 将接缝微调函数签名与调用改造为接收实际摆动侧脚部横向绝对坐标 `sw_x`（`_adjust_footfall_for_seams_and_edges(environment, sw_x, curr_lead_y, y0, y_tgt)`），结合左右脚脚后跟、踝关节与脚尖（22cm 刚性鞋底）真实三点网格支撑有效性判定，彻底消除中线偏置盲区；在 `tests/test_terrain_planning_contract.py` Group A 验证通过。

---

## 4. 接口合同缺口详情 (Interface Contract Gaps)

### FIND-R2-03 (对应历史 FIND-T01-01): `TerrainWalkAction` 吞没 `BridgeExecutionResult.success` 与物理约束失败
* **Source File**: `src/motion/terrain_walk.py`
* **Class / Function**: `TerrainWalkAction.execute()`
* **Exact Line Range**: Lines 1080–1145
* **Evidence Grade**: `STATIC_CONFIRMED`
* **Trigger Condition**: 发生 IK 不可达、关节越界（ROM 违规）或接触表面无效（`allows_regular_support=False`）。
* **Actual Behavior (修复前)**:
  `bridge_res = bridge_executor.execute_frame(...)` 执行后，代码仅读取了 `bridge_res.wbc_result.end_effectors`，对 `bridge_res.success` 与 `bridge_res.unmet_constraints` 完全不作检查。IK 超限仅打印 `[WARN]` 并自增计数器，整个 Action 照常返回完成状态；同时在 `if ms is None:` 分支存在使用弃用字段的失效死分支。
* **Expected Contract**:
  遵循统一执行协议，当底层 `bridge_res.success == False` 时，Action 层必须能够捕获该失败；要么阻断当前动作并触发回退/报警，要么在返回的 `ActionExecutionResult` 中显式标定执行失败并携带错误详情。严禁在骨骼未成功就位或受力违规时伪造动作成功。
* **Evidence**: 对比 `src/motion/framework.py:745–754`（`StartStopWalkAction` 规范实现），旧版 `terrain_walk.py` 全文没有任何一处引用 `bridge_res.success` 或 `bridge_res.unmet_constraints`。
* **Responsible Module**: `src/motion/terrain_walk.py`
* **Downstream Impact**: 当地形崎岖导致完全脱离人体解剖学极限时，系统不报错、不重试，生成断裂扭曲的无意义动画，使得自动化测试管线失去门禁拦截能力。
* **Classification**: `CONTRACT_GAP`
* **Blocks Further Development**: `NO (RESOLVED)`
* **Repair Status**: `FIXED / VERIFIED`
* **Fix & Verification Summary**:
  - 在 `src/motion/terrain_walk.py:1084–1100` 接入显式失败阻断：当 `not bridge_res.success` 时立即格式化 `unmet_constraints` 抛出结构化 `RuntimeError`，阻断不可行动作；当 `bridge_res.motion_state is None` 时抛出状态合同异常。
  - 完全移除旧版 `if ms is None:` 中包含弃用字段名（`linear_velocity_world` / `angular_velocity_world`）的死回退分支。
  - **斜坡脚踝摆动参数 22.0° vs 25.0° 专项审计与 17 帧遥测对齐 (REPAIR-03-CLOSE)**：
    - **背景**：上坡行进（15° ramp）第 4 步（Frames 71–87），摆动脚小腿屈曲深达 $-79.7^\circ$。在原 `swing_relax_amp = 22.0°` 下，小腿大角度旋转迫使踝关节背屈超出解剖界限（Frame 75 超出 $+0.364^\circ$，Frame 76 超出 $+0.285^\circ$），触发 Bridge 严格 ROM 门禁阻断。
    - **逐帧真实对比遥测数据（第 4 步 17 帧全量对比）**：
      | 帧号 (Frame) | 摆动进度 (alpha) | 22.0° 踝 X 角度 | 22.0° ROM 状态 | 25.0° 踝 X 角度 | 25.0° ROM 状态 | 25.0° 足底净空 (Clearance) |
      | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
      | 71 | 0.000 | 15.000° | OK | 15.000° | OK | 0.0 mm |
      | 72 | 0.062 | 26.541° | OK | 25.955° | OK | 18.2 mm |
      | 73 | 0.125 | 36.877° | OK | 35.732° | OK | 38.6 mm |
      | 74 | 0.188 | 44.477° | OK (安全裕度 0.523°) | 42.791° | OK (安全裕度 2.209°) | 59.8 mm |
      | **75** | **0.250** | **45.364°** | <span style="color:red;">**VIOLATION (+0.364°)**</span> | **43.244°** | **OK (安全裕度 1.756°)** | **78.4 mm** |
      | **76** | **0.312** | **45.285°** | <span style="color:red;">**VIOLATION (+0.285°)**</span> | **42.748°** | **OK (安全裕度 2.252°)** | **91.1 mm** |
      | 77 | 0.375 | 44.564° | OK (安全裕度 0.436°) | 41.654° | OK (安全裕度 3.346°) | 94.5 mm (最高点) |
      | 78 | 0.438 | 43.187° | OK | 39.957° | OK | 93.8 mm |
      | 79 | 0.500 | 41.042° | OK | 37.562° | OK | 90.1 mm |
      | 80 | 0.562 | 38.005° | OK | 34.398° | OK | 83.2 mm |
      | 81 | 0.625 | 34.004° | OK | 30.393° | OK | 72.8 mm |
      | 82 | 0.688 | 29.832° | OK | 26.241° | OK | 58.7 mm |
      | 83 | 0.750 | 25.864° | OK | 22.316° | OK | 41.5 mm |
      | 84 | 0.812 | 22.463° | OK | 19.167° | OK | 24.3 mm |
      | 85 | 0.875 | 19.589° | OK | 17.065° | OK | 10.2 mm |
      | 86 | 0.938 | 17.180° | OK | 15.753° | OK | 1.8 mm |
      | 87 | 1.000 | 15.000° | OK (精确对齐坡面) | 15.000° | OK (精确对齐坡面) | 0.0 mm (零穿透/零悬空) |
    - **独立多配置通用性验证矩阵 (Strides $\times$ Durations)**：
      | 步长 (Stride) | 单步帧数 (sf) | 22.0° 踝 X 最大超限量 | 25.0° 踝 X 最大值 | 25.0° 安全裕度 |
      | :---: | :---: | :---: | :---: | :---: |
      | 0.20 m | 16 frames | +0.000° (无超限) | 41.820° | 3.180° |
      | 0.25 m | 16 frames | +0.124° | 42.645° | 2.355° |
      | 0.30 m | 16 frames | +0.364° | 43.244° | 1.756° |
      | 0.35 m | 16 frames | +0.582° | 44.112° | 0.888° |
      | 0.30 m | 12 frames | +0.288° | 42.910° | 2.090° |
      | 0.30 m | 20 frames | +0.426° | 43.511° | 1.489° |
      | 0.30 m | 24 frames | +0.482° | 43.765° | 1.235° |
    - **结论与审查状态**：`25.0°` 解决的是上坡膝深屈下的真实人体解剖学应力耦合，全程保持零穿透、零悬空、精确贴坡，未放宽任何生理阈值。当前代码维持 `swing_relax_amp = 25.0°`，全量证据归档待独立审查批准。
  - **回归测试边界条件恢复与根因定位 (`tests/test_find_r2_02_contact_state_ownership.py`)**：
    - 恢复原边界条件 `stand_start_frames=2, step_frames=4, stand_stop_frames=2` 作为正式负向回归测试用例 `test_original_boundary_condition_failure_exposure`，严苛断言捕获 Frame 6 的 `KinematicBridge execution failed (unmet=1): foot_R (REACHABILITY)`。
    - **运动学根因确证**：在 4 帧极短步态中，摆动脚进度分母为 `dur - 1 = 3`，在 Frame 6 达到 $1.0$（落点 $y=0.30\text{m}$）；而根部位移样条分母为 `dur = 4`，在 Frame 6 仅达到 $75\%$（$y=0.1055\text{m}$）。25% 的时间相位差将腿部对角线欧氏距离拉扯至 0.8204m，超出最大腿长极限 0.8200m 0.4mm。Repair 03 严格失败阻断成功捕获了该真实不可达错误。
    - 针对接触状态所有权（Cases A–E），新增独立补充测试配置 `_execute_walk_supplementary(step_frames=8)`，在消除几何假性过伸的前提下完整覆盖多帧步态的 Bridge 接触状态传递。
  - 新增专用回归套件 `tests/test_terrain_walk_failure_propagation.py`（6/6 PASS），涵盖 WBC Reachability 失败、接触几何失败、ROM 违背、None 状态异常及平顺地形回归。
  - 全套验证通过：`quick` (18/18 PASS), `physics` (21/21 PASS), `motion` (11/11 PASS), `full` (35/35 PASS)。

---

### FIND-T01-08: 短步态周期下根部与摆动足插值分母不一致导致的运动学假性过伸 (Phase Lag Reachability Hyperextension)
* **Source File**: `src/motion/terrain_walk.py`
* **Class / Function**: `TerrainWalkAction.execute()`
* **Exact Line Range**: Lines 895–905 (`step_alpha = (current_frame - active_step.frame_start) / float(dur - 1)`) vs Lines 848–870 (`root_y` spline knots across `dur`)
* **Evidence Grade**: `STATIC_CONFIRMED`
* **Trigger Condition**: 步态周期配置极短（如 `step_frames=4`，`nominal_stride_m=0.30`）。
* **Actual Behavior**:
  足部进度归一化使用 `dur - 1`，在第 6 帧即达到 $1.0$（摆动脚落在 $y=0.30$m）；而根部位移样条节点基于 `[frame_start, frame_end]`（跨度 `dur=4`），在第 6 帧仅推进至 $u = 3/4 = 75\%$（根部位于 $y=0.1055$m）。根部比足部落点滞后 25%，导致骨盆与踝关节斜向欧氏距离达 0.8204m，超出腿部几何极限 0.8200m 0.4mm，被 Bridge 失败检查捕获抛出 `RuntimeError`。
* **Expected Contract**:
  根部推进与摆动足轨迹应严格采用统一的时间归一化基准，或在超短步态下实施步长与腿长几何约束校验，防止根部滞后拉扯造成几何假性过伸。
* **Responsible Module**: `src/motion/terrain_walk.py`
* **Downstream Impact**: 步态帧数配置过短时（$\le 4$ 帧），动作在到达落点瞬间由于骨盆未跟进而触发可达性报错。
* **Classification**: `CONTRACT_GAP`
* **Blocks Further Development**: `NO`
* **Repair Status**: `FIXED / VERIFIED` (已通过 `tests/test_find_r2_02_contact_state_ownership.py` 与 `tests/test_terrain_planning_contract.py` Group D 验证；将摆动脚进度归一化统一为 `float(dur)`，彻底消除 25% 相位差与 0.4mm 假性过伸，boundary 2/4/2 与 cadences 3/4/8 全量 0 不可达帧清洁通过)

---

### FIND-R2-04 (对应历史 FIND-T01-03): `ActionExecutionResult` 与 `MotionPlanner.execute()` 缺失动作失败处理合同
* **Source File**: `src/motion/framework.py`
* **Class / Function**: `ActionExecutionResult` / `MotionPlanner.execute()`
* **Exact Line Range**: Lines 455–486 (`ActionExecutionResult`), Lines 1045–1120 (`MotionPlanner.execute()`, 循环点 L1049–L1115)
* **Evidence Grade**: `STATIC_CONFIRMED`
* **Trigger Condition**: 序列化多动作规划中，前序 Action 发生不可达、物理违规或返回显式失败状态。
* **Actual Behavior (修复前)**:
  `ActionExecutionResult` 数据类缺少 `success: bool` 和 `unmet_constraints` 字段。`MotionPlanner.execute()` 采用盲目顺序流：
  ```python
  result = action.execute(current_state, context)
  action_results.append(result)
  current_state = result.final_state
  ```
  前序 Action 失败时，Planner 仍强行将失败动作的 `final_state` 作为后继状态调用下一动作，并将部分轨迹作为整体成功轨迹汇报。
* **Expected Contract**:
  Action 执行结果必须显式标明自身执行的成功状态与失败细节；当发生致死性物理违背时，`MotionPlanner` 必须阻断后续动作调用，防止脏状态污染，并抛出携带动作名称、失败原因与帧信息的结构化异常。
* **Evidence**: 审查修复前 `MotionPlanner.execute()` 源码，整段循环无任何 `if not result.success` 或约束检查逻辑。
* **Responsible Module**: `src/motion/framework.py`
* **Downstream Impact**: 复合动作在第一阶段已经失效崩溃的情况下，后续动作仍强行以崩溃状态作为基准继续求解，导致级联错误。
* **Classification**: `CONTRACT_GAP`
* **Blocks Further Development**: `NO (RESOLVED)`
* **Repair Status**: `FIXED / VERIFIED`
* **Fix & Verification Summary**:
  - 在 `src/motion/framework.py` 为 `ActionExecutionResult` 新增向后兼容字段：`success: bool = True`、`unmet_constraints: List[Any] = field(default_factory=list)`、`failure_reason: Optional[str] = None`、`failure_frame: Optional[int] = None`。
  - 新增 `__post_init__` 守卫方法，防止 `unreachable_count > 0` 或致死性未满足约束被默认 `success=True` 掩盖。
  - 引入 `is_fatal_constraint()` 约束鉴别器，严格区分致死性物理约束（`REACHABILITY`, `ROM_VIOLATION`, `ROM_CONFLICT`, `DISALLOWED_DOF` 等）与非致死性诊断/遥测警告。
  - 在 `MotionPlanner.execute()` 接入 5 重合同前置校验：
    1. 结果类型校验（确保为 `ActionExecutionResult`）；
    2. 动作成功状态与致死约束校验（捕获失败、致死约束或可达性超限，立即阻断并抛出结构化 `RuntimeError`，绝不调用后续动作，绝不传播终态）；
    3. 轨迹非空校验（严格拒绝声称成功但生成 0 帧轨迹的非法动作）；
    4. 轨迹首帧时间线连续性校验（`states[0].frame == current_state.frame`）；
    5. 终态一致性校验（`final_state.frame == states[-1].frame` 且位置偏差 $\le 0.1\text{mm}$）。
  - 在 `StartStopWalkAction` 与 `TerrainWalkAction` 结果构造中显式填写新字段，保持规范与修复 03 失败阻断无退化。
  - **修复 04 收尾加固 (REPAIR-04-CLOSE)**：修复 `is_fatal_constraint()` 严重程度判定优先级漏洞，确立致命物理类别（`REACHABILITY`, `ROM_VIOLATION`, `ROM_CONFLICT`, `DISALLOWED_DOF`, `COLLISION`, `CONTACT_FAILURE`, `CONTACT_GEOMETRY`, `ORIENTATION_ERROR`, `FATAL`）严格优先于调用方可选的 `is_fatal=False` 或 `severity="warning"` 降级标记，彻底杜绝真实物理失败被降级为普通警告；确立未知类别绝不静默视为安全；普通诊断信息（`WARNING`, `TELEMETRY`, `INFO`, `DIAGNOSTIC`）及无类别的诊断消息仍合规放行。
  - 专用针对性测试套件 `tests/test_motion_planner_result_contract.py` 扩充冲突严重程度与判定优先级矩阵至 10 项全部通过（10/10 PASS in 1.696s）。
  - 全量分层回归套件全部通过：`quick` (18/18 PASS), `physics` (21/21 PASS), `motion` (11/11 PASS), `full` (35/35 PASS)。

---

### FIND-R2-05: `ContactModel` 几何合规性校验与 `SupportType` 动态属性脱节
* **Source File**: `src/motion/contact_model.py`
* **Class / Function**: `ContactRecord.check_geometric_compliance()` / `MultiContactState.support_type`
* **Exact Line Range**: Lines 164–220 (`ContactRecord` compliance properties & setters), Lines 312–430 (`MultiContactState` support properties & `check_all_contacts`)
* **Evidence Grade**: `STATIC_CONFIRMED`
* **Trigger Condition**: 脚部处于 `ContactLifecycle.ESTABLISHED`，但在物理测量时发生穿透超过阈值（如 $> 10$mm）或悬空离开接触面（如 $> 15$mm）。
* **Actual Behavior (Before Fix)**:
  `check_geometric_compliance()` 返回 `GeometricConstraintResult(is_valid=False)`，但该函数属于只读方法，未将结果提交给 `ContactRecord`；随后访问动态属性 `MultiContactState.support_type` 时，由于其仅依靠 `[c for c in self.contacts.values() if c.is_active]` 计数，仍将该脚计为有效支撑，判定为 `SupportType.DOUBLE_STANCE`。此外，`check_all_contacts()` 在缺失肢体坐标时回退使用 `c.world_position` 导致伪造零误差合规。
* **Expected Contract**: 接触生命周期与瞬时有效支撑资格严格解耦。有效支撑资格必须同时满足接触生命周期已建立且当前帧几何合规校验通过；未测量状态（UNVALIDATED）严禁默认视为有效；缺失肢体测量显式记录确定性失败（MISSING_MEASUREMENT）；支撑拓扑分类（`active_contacts`, `supporting_limbs`, `is_flight`, `support_type`, `get_coplanar_support_polygon()`）必须作为单一事实源（SSOT）反映同一份有效支撑集合。
* **Evidence**: 原 `ContactRecord.is_active` 仅判断 `lifecycle == ESTABLISHED and contact_type != FREE`，完全不耦合 `GeometricConstraintResult`；修复后通过 `ContactRecord.is_effective_support` 实现双门禁闭环，`KinematicBridgeExecutor.execute_frame` 协同校验 `rec.is_lifecycle_active and not geom_res.is_valid` 保持错误传播。
* **Responsible Module**: `src/motion/contact_model.py`
* **Downstream Impact**: 动力学计算（如重力平衡、质心支撑多边形计算）在足部严重悬空或穿透时，仍按正常双支撑多边形计算，导致物理遥测数据失真。
* **Classification**: `CONTRACT_GAP (RESOLVED)`
* **Blocks Further Development**: `NO (RESOLVED)`
* **Repair Status**: `FIXED / VERIFIED`
* **Fix & Verification Summary**:
  1. `ContactRecord` 增加 `last_compliance_result` 字段，解耦原始生命周期查询（`is_lifecycle_active`）与瞬时有效支撑资格（`is_effective_support` / `is_active`），并在生命周期、接触类型或空间目标坐标变更时通过 `__setattr__` 自动重置为未验证（`UNVALIDATED`）；
  2. `MultiContactState` 统一以有效支撑集合作为唯一事实源（SSOT），驱动 `active_contacts`, `supporting_limbs`, `is_flight`, `support_type`, `active_contact_count` 以及 `get_coplanar_support_polygon()` 严格一致；
  3. `check_all_contacts()` 移除对 `c.world_position` 的兜底替换，确立缺失测量显式失败合同（`is_valid=False`, `MISSING_MEASUREMENT`, `total_position_error_m=inf`）；
  4. `KinematicBridgeExecutor.execute_frame()` 针对意图建立接触但几何违规的肢体（`rec.is_lifecycle_active and not geom_res.is_valid`）完整保留 `CONTACT_GEOMETRY` 失败报告链（`unmet_constraints`, `contact_geometry_errors`, `BridgeExecutionResult.success=False`）；
  5. 专用针对性测试套件 `tests/test_contact_model_geometry_support_contract.py` 覆盖 Group A（几何失败支撑拓扑降级）、Group B（违规类型与容差边界）、Group C（测量缺失与时序失效）、Group D（多接触拓扑分类）、Group E（真实 Bridge 几何失败端到端集成）共 14 项全绿通过（14/14 PASS in 0.224s）；
  6. 全量分层自动化回归全绿通过：`quick` (19/19 PASS), `physics` (22/22 PASS), `motion` (12/12 PASS), `full` (37/37 PASS)。
* **Suggested Repair Boundary**: `src/motion/contact_model.py` 内部解耦与状态提交，`src/motion/kinematic_bridge.py` 最小协同适配（Line 562）。
---

### FIND-R2-06 (对应历史 FIND-T01-05): 步态调度生成函数在环境查询未命中时的回退语义不一致
* **Source File**: `src/motion/terrain_walk.py`
* **Class / Function**: `build_terrain_step_schedule()` vs `plan_terrain_footsteps()`
* **Exact Line Range**: Lines 223–401 (`plan_terrain_footsteps`), Lines 404–520 (`build_terrain_step_schedule`)
* **Evidence Grade**: `STATIC_CONFIRMED`
* **Trigger Condition**: 在复杂 Mesh 地形边界或断崖边缘执行步态预规划。
* **Actual Behavior**:
  * `plan_terrain_footsteps()`：当 `query_surface_at` 失败或落点在不可支撑表面时，严格抛出 `ValueError`；
  * `build_terrain_step_schedule()`（遗留入口）：当查询失败时，无声回退到 `environment.ground_height_at(x, y)`，并将 `surface_id` 硬编码标定为 `"ground"`。
* **Expected Contract**: 统一步态预规划失败语义，真实 Mesh 模式下不允许出现“一处抛异常，另一处静默伪造平地支撑”的双重标准。
* **Evidence**: 对比两方法的实现代码分支，回退逻辑与异常抛出策略截然不同。
* **Responsible Module**: `src/motion/terrain_walk.py`
* **Downstream Impact**: 当使用不同入口函数进行规划时，产生非确定性行为。
* **Classification**: `CONTRACT_GAP (RESOLVED)`
* **Blocks Further Development**: `NO (RESOLVED)`
* **Repair Status**: `FIXED / VERIFIED`
* **Fix & Verification Summary**: 抽取统一内核 `_build_step_schedule_core()` 作为两套调度的单一事实源（SSOT）；`build_terrain_step_schedule` 与 `plan_terrain_footsteps` 共同委托核心实现；未命中 (NO_HIT) 与非支撑面 (`allows_regular_support=False`) 均严格抛出 `ValueError`，彻底杜绝回退 2.5D 与伪造 'default_ground'；在 `tests/test_terrain_planning_contract.py` Group B 验证通过。

---

### FIND-T01-06: `TerrainWalkAction.estimate_duration_frames` 环境源脱节
* **Source File**: `src/motion/terrain_walk.py`
* **Class / Function**: `TerrainWalkAction.estimate_duration_frames()`
* **Exact Line Range**: Lines 654–681
* **Evidence Grade**: `STATIC_CONFIRMED`
* **Trigger Condition**: 当 `TerrainWalkAction` 实例化时未显式传入 `environment`，而在 `execute()` 时才通过 `context.environment` 获取真实网格环境。
* **Actual Behavior**:
  `estimate_duration_frames` 检查 `self.environment` 为空，静默回退至解析平地假定计算步数与耗时。
* **Expected Contract**: 预估函数应接受 `context` 或统一从环境源读取，保证规划耗时与实际执行耗时一致。
* **Responsible Module**: `src/motion/terrain_walk.py`
* **Classification**: `CONTRACT_GAP`
* **Blocks Further Development**: `NO`
* **Repair Status**: `FIXED / VERIFIED` (已通过 `test_action_environment_binding.py` 4/4 PASS 验证，MotionPlanner 自动绑定权威环境，Action 估算严禁静默平地回退)

---

### FIND-T01-07: 负向行进步态规划跳步与终止缺陷
* **Source File**: `src/motion/terrain_walk.py`
* **Class / Function**: `plan_terrain_footsteps()`
* **Exact Line Range**: Lines 304–318
* **Evidence Grade**: `STATIC_CONFIRMED`
* **Trigger Condition**: 当 `route.target_pos` 的 $Y$ 坐标小于 `route.start_pos` 的 $Y$ 坐标（即需要倒退行走或向 $-Y$ 方向行走）时。
* **Actual Behavior**:
  循环终止条件 `while curr_lead_y + stride < y_tgt - (route.min_step_length_m * 0.5):` 立即判定为 False，直接跳过所有步态规划，返回仅含两个终点步的异常调度表。
* **Expected Contract**: 步态规划循环条件应基于标量有向距离或步数计数器判断，支持任意方向路线规划。
* **Responsible Module**: `src/motion/terrain_walk.py`
* **Classification**: `CONTRACT_GAP (RESOLVED)`
* **Blocks Further Development**: `NO (RESOLVED)`
* **Repair Status**: `FIXED / VERIFIED`
* **Fix & Verification Summary**: 修正终止条件为基于有向行进标量判定：`while abs(y_tgt - curr_lead_y) - stride_len >= route.min_step_length_m * 0.5:`；支持固定 X 走廊双向 (+Y / -Y) 对称步点生成；Hermite 样条一阶切线斜率自适应 travel 方向符号，保证 -Y 速度非正且根部位移严格单调递减；在 `tests/test_terrain_planning_contract.py` Group C 验证通过。

---


---

### FIND-R3-01: 控制器生命周期动态父级违规循环，且父级非空时 `set_foot_ik_target` 姿态未反解产生旋转偏差
> **状态边界与历史记录适用范围：** 本节原有 `CONTRACT_GAP (RESOLVED)`、`NO (RESOLVED)`、`FIXED / VERIFIED` 及修复与测试记录，描述原 09-B 修复与历史验收事实。该历史记录继续有效，不得删除或改写为历史未修复。后续 PKG-5 / 09-B-4 在原修复基础上进一步补强完整状态快照、Phase B 事务回滚、FootIK / KneePole 独立剪切拒绝以及数学边界测试，现已通过独立专项测试与分层回归。FIND-R3-01 当前最终状态为 `FIXED / VERIFIED`。本节当前状态以文件顶部摘要和第 8 节节点表为准。
* **Source Files**: `src/rig/foot_contact.py` / `src/rig/ik.py`
* **Class / Function**: `unlock_foot_contact()` / `setup_leg_ik()` / `reset_leg_ik()` / `set_foot_ik_target()`
* **Exact Line Range**: `foot_contact.py:149–192`; `ik.py:127–160, 232–260, 637–675`
* **Evidence Grade**: `STATIC_CONFIRMED`
* **Trigger Condition**:
  1. 初始化或动作重置（`setup_leg_ik` / `reset_leg_ik`）；
  2. 调用 `unlock_foot_contact(arm, side)` 未显式传入 `reparent_to_root=False`；
  3. 控制器处于父级非空状态下，角色 Root 或父级存在非零旋转（偏航、俯仰或倾斜），并调用 `set_foot_ik_target()`。
* **Actual Behavior (Before Fix)**:
  1. **跨生命周期父级切换循环**：`setup_leg_ik()` 与 `reset_leg_ik()` 曾强制设置 `ik_obj.parent = root_obj`；`lock_foot_contact()` 执行 `parent = None` 解绑；`unlock_foot_contact()` 默认参数 `reparent_to_root=True` 又重新挂载回 Root，构成动态挂载循环，直接违反架构门禁 Rule 7 恒定世界空间清规；
  2. **局部旋转未反解**：在父级非空时，`set_foot_ik_target()` 仅对位置进行了逆变换，`foot_rotation_deg` 却直接以世界欧拉角赋值给 `ik_obj.rotation_euler`（未进行局部旋转矩阵反解），导致脚部实际世界旋转叠加为 $R_{\text{parent}} \cdot R_{\text{world}}$，产生严重姿态偏角。
* **Expected Contract**:
  1. 控制器全生命周期恒定保持 `parent = None`，`unlock_foot_contact` 默认 `reparent_to_root=False`，显式请求 `reparent_to_root=True` 时严格抛出 `ValueError` 阻断非法挂载；
  2. `set_foot_ik_target` 姿态赋值在父级非空时基于有效父级矩阵 `eff_parent_mat = parent.matrix_world @ matrix_parent_inverse` 进行三维逆旋转转换，提取纯正交四元数姿态隔离缩放/剪切畸变，并将 `foot_rotation_deg=None` 严格映射为水平中立世界姿态；
  3. 解锁前后控制器世界空间位置、旋转平滑无跳变。
* **Affected Callers**:
  - `WholeBodyController.execute_frame()`
  - `WholeBodyController.reset_all_controls()`
  - `KinematicBridgeExecutor.reset()`
  - `MotionPlanner.execute()`
* **Contract Violation**:
  - 违反 `docs/ARCHITECTURE_CHANGE_GATE.md` 恒定世界空间清规；
  - 违反世界旋转输入数据合同。
* **Classification**: `CONTRACT_GAP (RESOLVED)`
* **Blocks Further Development**: `NO (RESOLVED)`
* **Repair Status**: `FIXED / VERIFIED`
* **Fix & Verification Summary**:
  1. **初始化与重置无父级不变量已闭环 (PKG-5 / WS-01)**：`setup_leg_ik()` 与 `reset_leg_ik()` 清除 `root_obj` 父级绑定，恒定保持 `parent = None` 并位于正确世界中立位姿，通过 `tests/test_leg_ik_worldspace_init_reset.py` 6 项独立测试验证。
  2. **世界旋转三维逆转换与 Phase A 原子性已闭环 (PKG-5 / 09-B)**：
     - 在 `src/rig/ik.py` 的 `set_foot_ik_target()` Phase A 中，计算 `eff_parent_mat = ik_obj.parent.matrix_world @ ik_obj.matrix_parent_inverse`，提取四元数正交旋转矩阵并反解局部欧拉角，严格避免欧拉角直接相减或缩放/剪切污染；
     - `foot_rotation_deg=None` 时显式按世界水平中立姿态 `Euler((0.0, 0.0, 0.0), 'XYZ')` 进行世界向局部反解，无论父级是否存在非零 3D 旋转，世界姿态恒定水平；
     - 校验局部姿态坐标有限性，仅在 Phase A 成功通过后才在 Phase B 提交至控制器，失败绝不污染骨架姿态。
  3. **解锁全生命周期 Parentless 与 4x4 世界矩阵 TRS 保持已闭环 (PKG-5 / 09-B 补正)**：
     - 在 `src/rig/foot_contact.py` 的 `unlock_foot_contact()` 中，将默认参数变更为 `reparent_to_root: bool = False`；
     - 若调用方显式传入 `reparent_to_root=True`，严格抛出 `ValueError`，彻底封死重新挂载分支；
     - 解锁前捕获 `FootIK` 与 `KneePole` 完整 4x4 世界矩阵并校验元素有限性，严密检测仿射剪切（Shear 偏差 $> 10^{-4}$ 抛出 `RuntimeError`）；
     - 解除父级并设置 `matrix_parent_inverse = Matrix.Identity(4)` 后，通过矩阵分解准确回写世界空间 `location`、`rotation_euler` 与 `scale`，视图层更新后断言矩阵最大差值 $< 10^{-4}$，确保解锁前后世界位置跳变 $< 10^{-5}$m、世界旋转跳变 $< 10^{-4}$rad、尺度跳变 $< 10^{-5}$。
  4. **专项测试修正与全量回归 (PKG5-09B-REVERIFICATION-CORRECTION)**：
     - 修正 `tests/test_leg_ik_world_rotation_contract.py` 中 TEST-02/03/04 父级逆矩阵抵消父级旋转的缺陷（置 Identity 且断言非零有效父级旋转）；
     - 扩充 TEST-05 4x4 矩阵与尺度断言、TEST-08 非法挂载不变量保持、TEST-09 16 元素全量不变性；
     - 新增 TEST-11（组合逆矩阵）、TEST-12（均匀缩放 0 误差与非均匀缩放剪切边界检测）、TEST-13（历史父级控制器解锁非单位尺度与局部旋转全保持场景）；
     - 专项测试全部 13 项在真实 Headless Blender 5.1 中 13/13 独立全绿通过 (2.38s)；
     - 历史测试 `test_leg_ik_worldspace_init_reset.py` (6/6 PASS), `test_leg_ik_ground_height_contract.py` (20/20 PASS), `legacy_leg_ik` (1/1 PASS), `legacy_foot_contact` (1/1 PASS) 全部通过；
     - 全量分层回归：Quick (19/19 PASS), Physics (25/25 PASS), Motion (12/12 PASS), Full (40/40 PASS) 全部通过；
     - 文档与符号门禁 `tests/audit_c2_final_inspector.py --verify-docs` 0 报错通过。
  5. **09-B-4 完整状态回滚、解锁事务与有效父级数学域补强（2026-11-02）**：
     - `_snapshot_leg_rig_state()` 捕获 4 个控制器与 6 根下肢骨骼，其中控制器快照 15 个字段、骨骼快照 8 个字段；
     - `_rollback_leg_rig_state()` 恢复并核验全部已保存状态字段；
     - `unlock_foot_contact()` 将 `is_locked` 写入、控制器解绑、TRS 恢复、视图层更新、后验验证与最终状态查询纳入 Phase B 事务保护；
     - TEST-22、TEST-23 分别验证 FootIK 与 KneePole 独立剪切拒绝；
     - TEST-24 注入提交后异常，验证控制器、6 根骨骼、锁定状态与 7 项锁定元数据完整恢复；
     - TEST-25 至 TEST-27 验证非有限矩阵、非仿射矩阵和退化尺度拒绝；
     - TEST-15 修正奇异矩阵断言语义，使用 `det == 0`，不修改生产阈值；
     - 09-B 专项测试 27/27 PASS；
     - 09-A Ground × Reach 20/20 PASS；
     - 08 Worldspace Init/Reset 6/6 PASS；
     - Quick 19/19、Physics 25/25、Motion 12/12、Full 40/40，均退出码 0，FAIL 0、SKIPPED 0、NOT_RUN 0；
     - 完整执行日志与报告归档在 `docs/evidence/PKG5_09B4/`。
* **Suggested Repair Boundary**: `src/rig/ik.py` (Lines 637–675), `src/rig/foot_contact.py` (Lines 149–210), `tests/test_leg_ik_world_rotation_contract.py`。

---

### FIND-R3-02: `set_foot_ik_target` 地面防穿透硬编码根节点高程，阻断非平整 3D 地形下潜
* **Source File**: `src/rig/ik.py`
* **Class / Function**: `set_foot_ik_target()`
* **Exact Line Range**: Lines 334–346
* **Evidence Grade**: `STATIC_CONFIRMED`
* **Trigger Condition**: 调用 `set_foot_ik_target()` 时开启 `clamp_ground=True`（默认值即为 `True`），且目标着地点低于当前 `CharacterRoot.location.z`（例如角色下坡、下楼梯或迈入低洼坑洞）。
* **Actual Behavior**:
  行 335–336 硬编码从 `root_obj.matrix_world.translation.z` 获取 `ground_z`，若 `applied.z < ground_z + ANKLE_REST_Z`，强制将足部高程抬升截断至 `root_obj.z + 0.07`m，导致下坡落点无法到达，引发虚假 IK 超限与悬空。生产代码中 `TerrainWalkAction` 不得不全流程强制 `clamp_ground=False` 以绕过该逻辑。
* **Expected Contract**:
  地面高程判定应支持传入显式 `ground_z`，或在非平地模式下默认关闭基于根节点高程的生硬截断，由上层环境射线查询与接触模型提供统一防穿透保护。
* **Downstream Impact**: 破坏 3D 复杂起伏地形与台阶下行运动能力；迫使上层动作逻辑必须绕开该参数。
* **Classification**: `CONTRACT_GAP (RESOLVED)`
* **Blocks Further Development**: `NO (RESOLVED)`
* **Repair Status**: `FIXED / VERIFIED`
* **Fix & Verification Summary**:
  - 在 `src/rig/ik.py` 的 `set_foot_ik_target` 中追加可选参数 `ground_z: Optional[float] = None`，足底高度与 `CharacterRoot` 世界高度彻底解耦，未指定时遵循历史平地基准 `0.0m`。
  - **三维 Ground × Reach 约束求解器工程收口 (PKG5-09A-COMPLETE-CONSTRAINT-CLOSURE)**：
    1. **四种约束模式全完备支持**：模式 A (关闭)、模式 B (仅 Ground)、模式 C (仅 Reach，确定性零距离方向)、模式 D (联合极值解析求解)。
    2. **解析几何全空间分类覆盖**：CASE-1 明确空域异常 (`GROUND_REACH_INFEASIBLE`)、CASE-2 顶部切点、CASE-3/4 球面与地面相交段最优候选求解、CASE-5 极低地面退化；杜绝虚构零半径交圆。
    3. **两阶段执行与原子性保证**：Phase A 完成全部坐标有限性验证、场景图同步及解析求解；Phase B 仅在验证通过后写入控制器并调用 prebend hint，写入前失败绝不污染骨架。
    4. **内部求解检验与真实性遥测**：求解完成严格验证约束满足性，异常时抛出 `GROUND_REACH_CONSTRAINT_UNSATISFIED`；真实输出 8 大遥测字段。
    5. **独立参考 Oracle 与参数化交叉检验**：实现独立 2D 网格与边界采样 Oracle，在 5mm 采样公差下与解析极值解 100% 吻合。
  - 针对专项测试 `tests/test_leg_ik_ground_height_contract.py`（保留 TEST-1 至 TEST-18，新增 TEST-19 分类法 A 至 T，新增 TEST-20 独立 Oracle 验证，共 20 项）以及世界空间初始化测试、历史 4C/4D、物理与 Bridge 测试、四级全量自动化回归（Quick 19/19, Physics 24/24, Motion 12/12, Full 39/39）100% 验证通过。
* **Suggested Repair Boundary**: 允许 `set_foot_ik_target` 传入外部 `ground_z`，并解耦与 `root_obj.z` 的绑定。

---

### FIND-R3-03: `unlock_foot_contact` 与 `reset_leg_ik` 支撑元数据混淆与跨动作残留
* **Source Files**: `src/rig/foot_contact.py` / `src/rig/ik.py`
* **Class / Function**: `FOOT_LOCK_METADATA_KEYS` / `lock_foot_contact()` / `unlock_foot_contact()` / `setup_leg_ik()` / `reset_leg_ik()` / `_snapshot_leg_rig_state()` / `_rollback_leg_rig_state()`
* **Exact Line Range**: `ik.py:40-48, 182-188, 272-278, 394-572`; `foot_contact.py:144-156, 217-224`
* **Evidence Grade**: `VERIFIED`
* **Trigger Condition**: 足部由锁定支撑（Stance）切换为摆动（Swing），或初始化/重置 `FootIK.<side>`。
* **Actual Behavior (修复前)**:
  函数仅将自定义属性 `ik_obj["is_locked"] = False`，此前写入的 7 项锁定几何元数据仍然持久留存在 Blender Empty 物体上。
* **Expected Contract**:
  以唯一不可变常量 `FOOT_LOCK_METADATA_KEYS` 收敛 7 项快照生命周期：解锁/初始化/重置同步清理全部 7 项元数据，重锁先全量写满 7 键再发布 `is_locked = True`，且事务回滚脱离 `IDPropertyArray` 完整恢复/核验存在性与数值。
* **Responsible Module**: `src/rig/foot_contact.py` / `src/rig/ik.py`
* **Classification**: `CONTRACT_GAP`
* **Blocks Further Development**: `NO (CLOSED)`
* **Repair Status**: `FIXED / VERIFIED (CLOSED — Task 11-A)`
* **Fix & Verification Summary**:
  - Task 11-A 提交 `0d7420bce8e2726eda6e7ec9b47096d8fc204264`（并经联合验收基线 `added88a7e27eaaa6d1644473d560c5dcf45bc80` + `07aec5d8d35e5d77ff956f160840d1c2491b770e` 收归 `master`）：在 `src/rig/ik.py` 定义 `FOOT_LOCK_METADATA_KEYS`，于 `setup_leg_ik()`、`reset_leg_ik()`、`unlock_foot_contact()` 清理 7 键，`lock_foot_contact()` 先全量重建再发布 `is_locked=True`，并在 `_snapshot_leg_rig_state()` / `_rollback_leg_rig_state()` 增加 7 键存在性与脱离 `IDPropertyArray` 值核验（保留无关自定义属性）。
  - 验证结果（`docs/evidence/11/unified_verification/`）：A01–A19 `19/19 PASS`（含独立进程场景重开 `PASS` 与未修改 `09-B-4` TEST-24 `PASS`）；五种生产动作 542 帧与 44 次支撑转换中锁脚控制器最大漂移 `0`；四级回归全 PASS。

---

### FIND-R3-04: `evaluate_foot_support` 充当隐式约束维持器，具有未声明的控制器强写入与骨骼修改副作用
* **Source File**: `src/rig/foot_contact.py` / `src/rig/ik.py` / `src/scene/playground_character_assembly.py`
* **Class / Function**: `get_leg_ik_state()` / `get_foot_support_state()` / `evaluate_foot_support()` / `unlock_foot_contact()`
* **Exact Line Range**: `ik.py:301-314`; `foot_contact.py:250-471`; `playground_character_assembly.py:726-730`
* **Evidence Grade**: `VERIFIED`
* **Trigger Condition**: 查询接口 `get_foot_support_state()` 原直接转调含骨骼预弯、解绑写变换与 `view_layer.update()` 副作用的 `evaluate_foot_support()`。
* **Expected Contract**:
  纯只读查询（`get_foot_support_state()` + `get_leg_ik_state(..., update_scene=False)`）必须零副作用读取已求解状态并严格拒斥缺失控制器或缺失/非法 7 项快照；主动支撑维持保留于 `evaluate_foot_support()`（写入前先校验锁定态完整性，维持后委托 `get_foot_support_state()`）。
* **Responsible Module**: `src/rig/foot_contact.py` / `src/rig/ik.py` / `src/scene/playground_character_assembly.py`
* **Classification**: `CONTRACT_GAP`
* **Blocks Further Development**: `NO (CLOSED)`
* **Repair Status**: `FIXED / VERIFIED (CLOSED — Task 11-B)`
* **Fix & Verification Summary**:
  - Task 11-B 提交 `e171b5b7fa98351264c2bd2f7c91a5c2c4816104` 及 BUG-01 准入修复 `added88a7e27eaaa6d1644473d560c5dcf45bc80`（证据提交 `07aec5d8d35e5d77ff956f160840d1c2491b770e`，收归 `master`）：将状态/可达性/漂移计算迁移至零副作用 `get_foot_support_state()`；`get_leg_ik_state(..., *, update_scene: bool = True)` 支持无刷新读取；`evaluate_foot_support()` 在 `_ensure_ik_controls()` 前先核验已有锁定态并拒绝缺失 `KneePole` 或残缺快照；`unlock_foot_contact()` 在 Phase B 事务内显式执行预弯与刷新；`playground_character_assembly.py` Stage D 改用纯查询；`WholeBodyController`、`ContactConstraintAdapter`、`move_character_root_with_support()` 等主动维持调用者兼容保留。
  - 验证结果（`docs/evidence/11/unified_verification/`）：B01–B20 `20/20 PASS`（B08 37 项子测试全部通过）、WBC 历史失败合同 `CONTRACT10-01..06` `6/6 PASS`、`legacy_foot_contact` `PASS`（原 `.blend` 未改），四级 `--fail-fast` 回归（`quick` 19/19、`physics` 27/27、`motion` 12/12、`full` 42/42）全部通过。

---

### FIND-R4-01: 场景装配与生成函数缺乏执行失败阻断合同，无条件标定通过并写盘生成 Blend 文件
* **Source File**: `src/scene/playground_terrain_traversal.py`
* **Class / Function**: `generate_dynamics_playground_environment_gate01_u3_blend()`
* **Exact Line Range**: Lines 633–640, 689, 704
* **Evidence Grade**: `STATIC_CONFIRMED`
* **Trigger Condition**: 规划步态在物理执行时遇到不可达、断崖踩空或 IK 严重超限，但场景生成脚本无条件执行。
* **Actual Behavior**:
  行 633–640 打印 `[WARN] Frame ... IK unreachable: ...`，仅累加计数器 `unreachable_count`。在行 689, 704 无视计数器，无条件保存 `.blend` 文件，并在导出的 JSON 元数据中硬编码 `"continuous_without_exemption": True`。
* **Expected Contract**:
  场景集成生产脚本在存在不可达帧或接触违背时，应根据容差阈值抛出异常或在报告中如实标定失败，阻止在致命物理违规下伪造成功交付。
* **Evidence**:
  ```python
  # src/scene/playground_terrain_traversal.py:689
  bpy.ops.wm.save_as_mainfile(filepath=blend_path)
  # src/scene/playground_terrain_traversal.py:704
  "continuous_without_exemption": True,
  ```
* **Responsible Module**: `src/scene/playground_terrain_traversal.py`
* **Downstream Impact**: 测试套件若仅检查 `.blend` 文件存在与 JSON 元数据，将无法感知动作执行中的隐蔽物理崩溃。
* **Classification**: `CONTRACT_GAP`
* **Blocks Further Development**: `NO` (归属于 PKG-3 失败传播与执行器合同闭环)
* **Repair Status**: `FIXED / VERIFIED` (已通过 `test_scene_save_gate.py` 3/3 PASS 验证，引入 `verify_scene_execution_gate()` 严苛校验成功状态、不可达计数、致命约束与连续性，失败时严禁落盘 `.blend` 文件)
* **Suggested Repair Boundary**: 在 `playground_terrain_traversal.py` 中引入 `strict_validation: bool = False` 参数，若开启且 `unreachable_count > 0`，标定动作失败并抛出异常，或在 summary JSON 中如实记录 `continuous_without_exemption = (unreachable_count == 0)`。

---

### FIND-R4-02: 2.5D 高程与法线查询接口在未命中时隐式回退平地并脱节支撑有效性校验
* **Source Files**: `src/scene/environment_query.py` / `src/scene/blender_mesh_query_adapter.py`
* **Class / Function**: `DynamicsEnvironmentQuery.ground_height_at()`, `surface_normal_at()` / `BlenderMeshQueryAdapter.surface_normal_at()`, `query_ground_support_at()` / `EnvironmentQuery.query_ground_support_at()`
* **Exact Line Range**: `environment_query.py:402, 588–593, 610–615`; `blender_mesh_query_adapter.py:885–892`
* **Evidence Grade**: `STATIC_CONFIRMED`
* **Trigger Condition**: 在地形外部（边界外）或落点在垂直陡峭岩壁（`allows_regular_support=False`）时调用 2.5D 查询接口。
* **Actual Behavior**:
  1. `environment_query.py:592–593`，当 `support.allows_regular_support == False` 或未击中 Mesh 时，无声回退到 `self.ground_z` (0.0m)；`surface_normal_at` (L614–615) 静默返回 `(0.0, 0.0, 1.0)`；
  2. `blender_mesh_query_adapter.py:890`，`surface_normal_at` 仅检查 `res.success`，完全忽略 `allows_regular_support`，导致在不可支撑的断崖峭壁上返回了峭壁法线，而在相同位置调用 `ground_height_at` 却返回了 0.0m，造成高程与法线空间语义脱节；
  3. 基类 `EnvironmentQuery.query_ground_support_at:402` 在几何非支撑表面上仍然返回 `success=True`。
* **Expected Contract**: 2.5D 适配器应与 3D 几何支撑判定严格对齐，支持显式未命中返回（如 `default=None`）或在非支撑表面引发清晰报警，杜绝在复杂地形外部伪造 0.0m 平地。
* **Evidence**:
  ```python
  # src/scene/environment_query.py:592-593
  if not support.allows_regular_support:
      return self.ground_z
  # src/scene/blender_mesh_query_adapter.py:890
  if res.success:
      return res.normal_world
  ```
* **Responsible Module**: `src/scene/environment_query.py` / `src/scene/blender_mesh_query_adapter.py`
* **Downstream Impact**: 当上层动作或步态规划直接调用 2.5D 查询快捷接口时，无法感知足底悬空或悬崖边界，可能误入悬崖外部。
* **Classification**: `CONTRACT_GAP`
* **Blocks Further Development**: `NO` (归属于 PKG-4 步态规划精度与环境感知健壮性)
* **Repair Status**: `FIXED / VERIFIED` (已通过 `test_environment_query_contract.py` 8/8 PASS 验证，Mesh 模式下未命中或非支撑面严格返回 `None` 消除虚假 0.0m 回退，`query_ground_support_at` 严格在非支撑面返回 `success=False`)
* **Suggested Repair Boundary**: 增强 2.5D 查询的可配置失败策略，统一对齐 `SurfaceSupportResult.allows_regular_support`。

---

## 5. 已知设计限制 (Known Design Limitations)

* **LIMIT-01: 固定 $X$ 走廊双向（$+Y$ 与 $-Y$）导航支持**:
  经 FIND-T01-07 修复后，`TerrainWalkAction` 已完整支持固定 X 走廊的正向 (+Y) 与反向 (-Y) 行走规划与执行。非固定 X 走廊任意偏航角（Yaw）导航将在后续阶段推进。
* **LIMIT-02: 上肢开环正向运动学（FK）摆臂**:
  在行进过程中，手臂摆动由纯正弦经验公式生成并以欧拉角写入 WBC FK，手臂 IK 解算器处于休眠挂起状态。这满足当前步态自然度需求，但不支持行进中的动态触碰与抓握。
* **LIMIT-03: IK 超限单向开环警报**:
  WBC 检测到 IK 目标超出肢体极限长度时，将拉伸截断至极限位置并记录 `UnmetConstraint`，但执行链缺乏“由于腿长不够而自动降低骨盆高度”的自适应全身闭环调整。

---

## 6. 未验证项 (Unverified Items)

* **UNVERIFIED-01: 全身多接触动力学求解稳定性**:
  当未来激活手部支撑时（手脚 4 点接触），`WholeBodyController` 中手臂 IK 与腿部 IK 同时锁定时质心与骨盆的姿态平衡尚未在真实三维物理场景中完整验证。
* **UNVERIFIED-02: 极端负高程（大落差跳跃/坠落）下的插值连续性**:
  当前 S1/S2 摆动脚修复主要针对台阶与连续坡道，尚未在大落差（$> 0.8$m）瞬时断崖下进行数值平滑与冲击吸收验证。

---

## 7. 集中修复建议与维护包划分 (Remediation Roadmap)

> **历史路线图快照（非当前任务状态）**：本节保留原 R1–R4 审计后形成的维护包划分、依赖拓扑和早期任务建议，用于追溯历史规划。正文中的“待处理 09-B”仅代表该规划形成时的状态，不代表当前任务仍未完成。当前 PKG-5 状态以文件顶部摘要及第 8 节节点表为准：09-B-4 已验收，10-A 已归档，10-B `COMPLETED — OWNER ACCEPTED — MERGED TO MASTER`（`c45a40cbd8bfffb0447ee73bd18bccff85d6f37e`）；10-C `COMPLETED — OWNER ACCEPTED — MERGED TO MASTER`（`f2501ddc7d610d554d1e813b13564ea56ce2b51a`）；10-D `NEXT — AUDIT ONLY — NOT STARTED`；FIND-R3-03 与 FIND-R3-04 仍归属 Task 11。不得使用本节历史规划文字覆盖当前验收状态。

> **权威修复方案与详细回归规划**：详见独立维护包文档 [`docs/audit/production_interface/REPAIR_GROUPING.md`](REPAIR_GROUPING.md)。

根据门禁规则与依赖拓扑，将全生命周期 R1–R4 全部去重问题（共 15 项：3 项缺陷，12 项合同缺口）划分为 5 个原子维护包：

```mermaid
flowchart TD
    PKG1["Package 1: Bridge 健壮性与枚举修复<br>(FIND-R2-01)"] --> PKG2["Package 2: 状态所有权与接触记录保护<br>(FIND-R2-02)"]
    PKG2 --> PKG3["Package 3: 全链路失败传播与执行器合同闭环<br>(FIND-R2-03, FIND-R2-04, FIND-R4-01)"]
    PKG3 --> PKG4["Package 4: 规划精度与健壮性优化<br>(FIND-R2-05, FIND-R2-06, FIND-R2-07, FIND-T01-06, FIND-T01-07, FIND-R4-02)"]
    PKG3 --> PKG5["Package 5: Rig 与 IK 空间坐标、支撑锁定与副作用拆分修复<br>(FIND-R3-01, FIND-R3-02, FIND-R3-03, FIND-R3-04)"]
```

1. **维护包 1: Bridge 执行器异常安全与枚举修复 (Bridge Robustness)** `[FIXED / VERIFIED]`:
   - 修复目标：`FIND-R2-01`。
   - 状态：**已修复并通过全量回归验证**。已将 `kinematic_bridge.py:512` 非法枚举替换为 `ContactLifecycle.CANDIDATE`，消除致命崩溃隐患。针对性测试 `tests/test_find_r2_01_hand_contact_lifecycle.py` 4/4 PASS。
2. **维护包 2: 状态所有权与物理接触记录保护 (State Integrity)**:
   - 修复目标：`FIND-R2-02`。
   - 移除 `terrain_walk.py:1138` 对 `contacts` 字典的恶意覆写，保护真实物理接触数据。
3. **维护包 3: 全链路失败传播与执行器合同闭环 (Error Propagation Contract)**:
   - 修复目标：`FIND-R2-03`, `FIND-R2-04`, `FIND-R4-01`。
   - 在 `ActionExecutionResult` 增加成功状态，在 `TerrainWalkAction` 接入 `bridge_res.success` 校验，在 `playground_terrain_traversal.py` 接入失败阻断合同。
4. **维护包 4: 步态规划精度与环境感知健壮性 (Footfall Planning Precision & Robustness)**:
   - 修复目标：`FIND-R2-05`, `FIND-R2-06`, `FIND-R2-07`, `FIND-T01-06`, `FIND-T01-07`, `FIND-R4-02`。
   - 消除接缝探测坐标偏置，统一步态规划未命中策略、负向行进支持与 2.5D 高程/法线支撑有效性对齐。
5. **维护包 5: Rig 与 IK 空间坐标不变量、支撑锁定与副作用解耦 (Rig & IK Spatial Invariance & Side Effects)**:
   - 修复目标：`FIND-R3-01`, `FIND-R3-02`, `FIND-R3-03`, `FIND-R3-04`。
   - **当前进展（以本文件顶部与 Section 8 为准）**：
     - `WS-01`：初始化与重置控制器世界空间无父级合同已完成；
     - `08 Rig`：刚体平移与世界空间隔离回归已完成；
     - `09-A`：Ground × Reach 三维约束求解器已完成并验证；
     - `09-B`：世界旋转、有效父级变换、状态完整性及解锁事务补强已完成，最近节点 09-B-4 为 `ACCEPTED — VERIFIED`；
     - `10 Upper-Limb IK/FK`：10-A 已归档；10-B `COMPLETED — OWNER ACCEPTED — MERGED TO MASTER`（`c45a40cbd8bfffb0447ee73bd18bccff85d6f37e`）；10-C `COMPLETED — OWNER ACCEPTED — MERGED TO MASTER`（`f2501ddc7d610d554d1e813b13564ea56ce2b51a`）；10-D `COMPLETED — OWNER ACCEPTED — MERGED TO MASTER`（`824c52ec` / `7f14ff72`）；
     - `11 FootLock`：`FIND-R3-03` 与 `FIND-R3-04` 已于 Task 11（`11-A` + `11-B`）关闭并合并至 `master`；
     - `12 联合验收`：`COMPLETED — OWNER ACCEPTED — MERGED TO MASTER`（`Task 12-A/B/C/D COMPLETED`，`Task 12-D BUG-01 CLOSED`，`eee276b39d` / `90f4628a0c` / `e15d342b80` / `d1645452`）；**PKG-5 全部完成并合入 `master`**；Phase 7B（7B-1 至 7B-4）`COMPLETED — OWNER ACCEPTED — MERGED TO MASTER`（`1cc2a4b1`）。Phase 7B 已收归 `master`。`Phase 7C` 五节点划分已获负责人批准。`Task 7C-1`：`SPECIALIZED VERIFIED — OWNER ACCEPTED`，Blender 5.1.1 专项 T01–T12 全部通过（12 PASS / 0 FAIL / 0 ERROR / 0 SKIP / 0 NOT_RUN，退出码 0），冻结生产提交 `9311cfef22ac8c8651d97bcd9d00dca41dbb57fa`，证据提交 `7820fe9aec9d9831ec986ec2e3558777e48c7dc8`，证据目录 `docs/evidence/7c-1/verification/`。缓存导致的证据交付阻塞已完成完整性复核，不登记生产 BUG。`Task 7C-2`：`SPECIALIZED VERIFIED — OWNER ACCEPTED`，Blender 5.1.1 专项 T01–T16 全部通过（16 PASS / 0 FAIL / 0 ERROR / 0 SKIP / 0 NOT_RUN，退出码 0），`BUG-01 CLOSED`。冻结生产提交 `51ea7a61a9e0fe86569649b2bef0da5592e8eefb`，证据提交 `b8564d64f47567084b714ec955cb5e203953b224`，证据目录 `docs/evidence/7c-2/verification/`。有效接触至单边受力约束转换已通过专项验收；有效 GRASP 仍明确拒绝，不宣称已实现双边抓握动力学。`Task 7C-3`：`SPECIALIZED VERIFIED — OWNER ACCEPTED`，Blender 5.1.1 专项 T01–T20 全部通过（20 PASS / 0 FAIL / 0 ERROR / 0 SKIP / 0 NOT_RUN，退出码 0），冻结生产提交 `51aa68f5ad53d09efa202e207509cffe141b7831`，证据提交 `36c816f215d9d2a7f5aa9a8068ea9eb2034d3101`，证据目录 `docs/evidence/7c-3/verification/`。完整 SE(3) 候选运动目标及数学准入合同已通过专项验收。7C-1 至7C-3累计专项48/48 PASS。`Task 7C-4`：`COMPLETED — OWNER ACCEPTED`，冻结生产提交 `0082b3d775cb14b61d724432a71c98f3c02a2f16`，专项 T01–T30 全部通过（30/30 PASS），FIX-1 BUG-01、BUG-02、BUG-03 CLOSED。完整Root四元数姿态、ROOT_LOCAL三维映射、真实接触几何、白盒无摩擦单边接触、唯一生产链动力学接入及实际人体反馈均已通过验收。`Task 7C-5`：`COMPLETED — OWNER ACCEPTED`。Blender 5.1.1（Build Hash `b70da489d7f4`）全部 G01–G23 最终通过：7C联合专项78/78，7B联合专项46/46，独立历史合同47/47，FootLock 38/38，WBC 20/20，Bridge 19/19，遥测所有权17/17，连续动作3/3，独立进程重开2/2；四级统一回归 quick 19/19、physics 27/27、motion 12/12、full 42/42。专项及独立历史合同合计270项，四级回归100套次，分别统计；最终全部必要测试通过，FAIL/ERROR/SKIP/NOT_RUN均为0。第一轮T05测试初始条件BUG-01 CLOSED；第二轮G19启动封装错误已纠正，不登记生产BUG。三轮原始证据完整保留，目录 `docs/evidence/7c-5/final_acceptance/`、`docs/evidence/7c-5/final_acceptance_round2/`、`docs/evidence/7c-5/final_acceptance_round3/`；证据提交 `46f12fd30f10132b03648c7c91d38b99f6bfe982`、`4e18b0adb27f201886e8c55d40e09af8f03a383d`、`6d60bd58089598771a53fb59068ce5c0e3c6d12e`。原始404份output资产及训练场SHA-256保持不变。Phase 7C五节点全部完成并获负责人批准收归master，实际收归状态以Git引用核验为准。Phase 7D多关节动态协调已完成阶段级独立架构审计，五节点划分获项目负责人批准。7D-1负责广义姿态与真实关节空间数据合同；7D-2负责关节至分段运动及全身CoM微分映射；7D-3负责关节动量映射与整体/内部运动分解；7D-4负责约束下多关节协调及唯一生产链接入；7D-5负责真实连续动态协调及独立Blender场景验收。优先复用现有骨架、质量模型、运动学、惯性、ROM、IK/FK、Bridge、WBC及动力学求解器，仅对经独立审计确认的必要能力缺口进行最小补充。7D-1至7D-4逐节点实施并接受静态审查，不逐节点执行专项测试；全部专项脚本及7D-5验收脚本准备完成并经静态审查后，集中执行7D-1至7D-4专项、独立外部测试、对抗测试及四级统一回归。7D-5真实场景验证单独启动Blender执行，不纳入四级统一回归，不重复计数。Task 7D-1已完成实施及独立静态审查，冻结提交71e5e9ad29b6e6e08be42478bc9682214dc34a64，BUG-01代码修复完成，18项专项测试待最终集中执行。Task 7D-2已完成实施及独立静态审查，冻结提交4260a7cfdd405c7a13c76a9377dc25ea92124b31，BUG-01代码修复完成，12项专项测试待最终集中执行。Task 7D-3已完成实施及独立静态审查，冻结提交f2a6d86e4bc1be2c5ae578f288ab0cd1c08b2464，12项专项测试待最终集中执行。历史状态记录：7D-4 当时处于收尾阶段，控制权依赖审计中。7D-5 为 `FROZEN`，尚未正式进入。数学对照实验当时暂停，此前有限人体迭代修正 TASK 已撤销，当时未授权任何 BUG 代码修复。AUTOMATED_PASS不等于人工视觉验收；不得宣称完整多关节动力学、双边抓握动力学、摩擦动力学或连续跑酷已经实现。

---

## 8. PKG-5 修复节点与 Finding 映射

本节是当前 PKG-5 节点与 Finding 状态的权威映射。

不得凭模块名称自行创造任务编号。

| 修复节点 | 对应 Finding / 范围 | 具体内容 | 当前状态 |
|---|---|---|---|
| 08 Rig | FIND-R3-01 的早期生命周期部分 | 控制器世界空间与刚体平移隔离 | `COMPLETED / VERIFIED` |
| 09-A | FIND-R3-02 | 下肢 Ground × Reach 三维高程和可达域约束 | `COMPLETED / VERIFIED` |
| 09-B | FIND-R3-01 | 世界旋转、有效父级矩阵、控制器生命周期与失败原子性 | `ACCEPTED — VERIFIED`，最近补强节点 09-B-4 |
| 10 | Upper-Limb IK/FK | 双臂独立目标、FK 摆臂解耦、手腕空间合同及接口审计 | `COMPLETED`（10-A 已归档；10-B `c45a40c`；10-C `f2501ddc`；10-D `824c52ec` / `7f14ff72`） |
| 11 | FIND-R3-03、FIND-R3-04 | FootLock 元数据生命周期、查询与支撑维持副作用合同 | `COMPLETED — OWNER ACCEPTED — MERGED TO MASTER`（`added88a7e` / `07aec5d8`，证据 `docs/evidence/11/unified_verification/`） |
| **12** | **PKG-5 综合闭环（含 Task 12-D BUG-01）** | **12-A WBC 单帧与 ROM 后反馈收敛、12-B Bridge 提交门禁、12-C 所有权收敛、12-D 联合专项与四级最终回归** | **`COMPLETED — OWNER ACCEPTED — MERGED TO MASTER`**（`12-A/B/C/D COMPLETED`、`12-D BUG-01 CLOSED`；`eee276b39d` / `90f4628a0c` / `e15d342b80`，证据 `docs/evidence/12/final_acceptance/`） |

### 8.1 既有 Finding 的修复归属

| Finding ID | 归属 | 修复内容 | 状态口径 |
|---|---|---|---|
| FIND-R2-01 | 历史 Bridge 修复 | 非法 ContactLifecycle 枚举引用 | 历史已修复 |
| FIND-R2-02 | 历史 TerrainWalk / Bridge 接口修复 | 接触数据被错误覆写 | 历史已修复 |
| FIND-R2-03 | 历史 Bridge 执行合同修复 | 执行失败未正确传播 | 历史已修复 |
| FIND-R2-04 | 历史 MotionPlanner / Bridge 修复 | 统一执行结果和失败阻断 | 历史已修复 |
| FIND-R2-05 | 历史 ContactModel / Bridge 修复 | 几何合规与支撑拓扑语义不一致 | 历史已修复 |
| FIND-R2-06 | 历史 TerrainWalk 修复 | 步态计划与步态调度回退语义不一致 | 历史已修复 |
| FIND-R2-07 | 历史 TerrainWalk 修复 | 接缝和边缘检测横向偏置 | 历史已修复 |
| FIND-T01-06 | 历史环境所有权修复 | 动作与环境实例绑定不一致 | 历史已修复 |
| FIND-T01-07 | 历史 TerrainWalk 修复 | 负向方向步态循环错误 | 历史已修复 |
| FIND-T01-08 | 历史 TerrainWalk 修复 | 根轨迹与摆动脚时间归一化不一致 | 历史已修复 |
| FIND-R3-01 | 08 Rig / 09-B | 控制器父级生命周期与世界旋转合同 | `FIXED / VERIFIED`，09-B-4 补强与测试证据已完成 |
| FIND-R3-02 | 09-A | 下肢 Ground × Reach 数学约束 | `FIXED / VERIFIED` |
| FIND-R3-03 | 11-A FootLock | 7 项锁定元数据生命周期与脱离 `IDPropertyArray` 回滚覆盖 | **`FIXED / VERIFIED`（CLOSED — Task 11-A）** |
| FIND-R3-04 | 11-B FootLock | 纯查询 `get_foot_support_state()` 与主动维持 `evaluate_foot_support()` 职责边界分离 | **`FIXED / VERIFIED`（CLOSED — Task 11-B）** |
| FIND-R4-01 | 历史场景执行门禁修复 | 失败场景仍可能落盘或伪报成功 | 历史已修复 |
| FIND-R4-02 | 历史 Environment Query 修复 | 无有效支撑面的错误回退 | 历史已修复 |

## 9. 全项目模块独立审计范围

本表是后续独立审计的覆盖范围，不代表每个模块已经发现缺陷。

一个模块需要先独立审计，再参与跨模块综合验收。

| 模块 | 源码文件 | 必须检查的内容 | 对应节点 | 当前状态 |
|---|---|---|---|---|
| Lower-Limb IK | `src/rig/ik.py` | 有效父级变换、空间合同、可达域、有限性、事务与回滚 | 09-A、09-B、11 | `COMPLETED / VERIFIED` |
| Upper-Limb IK | `src/rig/arm_ik.py` | 双臂目标、世界空间变换、旋转映射、pole、非有限输入、回滚和左右独立性 | 10 | `COMPLETED`（10-B/10-C/10-D 已合入） |
| FootLock | `src/rig/foot_contact.py` | 锁定、解锁、元数据、状态读取、副作用与漂移保持 | 11 | **`COMPLETED / VERIFIED`（`FIND-R3-03` / `FIND-R3-04` 已关闭）** |
| FK / Pose | `src/rig/pose.py`、`src/motion/whole_body_controller.py` | FK 目标、骨骼本地姿态、约束权重、IK/FK 切换和姿态所有权 | 10 / 12 | 待独立审计 |
| WBC | `src/motion/whole_body_controller.py` | 分阶段写入、输入输出合同、失败传播、事务原子性、末端追踪与 ROM | 12 | 待独立审计 |
| Bridge | `src/motion/kinematic_bridge.py` | 帧级协议、WBC 结果、接触遥测、失败处理、关键帧和状态提交 | 12 | 待独立审计 |
| MotionPlanner / Action | `src/motion/framework.py`、`src/motion/terrain_walk.py` | 时间轴、动作切换、失败阻断、历史动作连续性、环境所有权 | 12 | 待独立审计 |
| CoM | `src/motion/rigid_link.py` | 质量分布、坐标变换、质量归一化、缺失骨骼处理及非破坏性读取 | 12 | 待独立审计 |
| BodyKinematics | `src/motion/body_kinematics.py` | 时间步长、快照、速度与角速度差分、历史状态更新和连续帧一致性 | 12 | 待独立审计 |
| BodyInertia | `src/motion/body_inertia.py` | 局部惯性张量、世界变换、平行轴定理、角动量分解和数值稳定性 | 12 | 待独立审计 |
| ContactModel | `src/motion/contact_model.py` | 接触生命周期、几何约束、支撑分类、记录更新和状态一致性 | 12 | 待独立审计 |
| Joint ROM | `src/motion/joint_limits.py` | 关节活动范围、欧拉角与相对旋转、截断后末端冲突和失败语义 | 10 / 12 | 待独立审计 |
| Environment Query | `src/scene/environment_query.py`、`src/scene/blender_mesh_query_adapter.py` | 网格查询、支撑过滤、几何失效和失败传播 | 历史 R4 基线 | 历史修复，按联合回归复核 |
| 纯 Python 数值动力学 | `contact_dynamics.py`、`contact_force_solver.py`、`forward_dynamics.py`、`closed_loop_dynamics.py` | 数学内核、物理单位、状态原子性和跨宿主隔离 | 7C 已完成合流 | 保留独立数学内核，经唯一Bridge生产链完成动力学反馈验收 |

## 10. 尚待核验的跨模块审计候选

以下项目是从当前源码结构和历史记录中提取出的核验目标。

**它们不是新的已确认 Finding，不计入原有 16 项。**

没有完成真实触发测试前，不得把它们改写成确认缺陷。

### 10.1 WBC 全帧写入和失败原子性

源码：`src/motion/whole_body_controller.py`

`execute_frame()` 会依次执行：

1. Root / Pelvis 基座写入。
2. Spine / Neck / Head 与 FK 旋转分发。
3. 双腿 IK 与 FootLock 调用。
4. 双臂 IK 调用。
5. 场景更新和末端追踪。
6. ROM 校验及可选截断。
7. CoM 评估。

需核验：

- 某一阶段抛出异常后，前序写入是否可能残留。
- WBC 的失败结果是否保留真实骨架状态。
- 两侧 IK 是否可能出现单侧完成、单侧失败。
- ROM 截断后实际末端误差是否真实反映到结果。
- 单帧 WBC 执行是否需要事务级快照和回滚。

目前仅登记为独立审计候选，不得直接认定存在缺陷。

### 10.2 Bridge 失败帧提交和关键帧门禁

源码：`src/motion/kinematic_bridge.py`

当前代码的 Phase 6 包含关键帧插入和状态构造；最终 `overall_success` 在后续计算。

需核验：

- WBC 失败时是否仍应写入关键帧。
- 几何接触失败时是否仍应提交当前帧状态。
- 失败帧是否更新 `_last_time_sec`、`_last_frame` 与内部接触状态。
- MotionPlanner 是否正确阻止后续错误状态传播。
- 失败帧是否可能被误认为有效连续动画的一部分。

目前仅登记为跨模块审计候选，不得直接认定存在缺陷。

### 10.3 Task 10：上肢 IK/FK 接口与独立运动审计候选

本节记录 PKG-5 / Task 10 的第一轮静态代码审计结果。

重要证据边界：

- 以下内容是基于当前源码检查得出的具体审计候选。
- 它们尚未全部经过独立 Blender 故障注入或动态复现。
- 它们不是新的已确认 Finding。
- 不计入原有 16 项 Finding。
- 不得提前创建新的 Finding ID。
- 每一项必须在实际修复前先通过有针对性的测试确认真实行为。
- 如果动态测试证明某项不构成缺陷，必须保留测试证据并明确记录，不得为了实现预定修复而强行制造问题。

当前对应源码基准：`696b03200ade479b4db02c0ed9f451259fac8a29`

#### 10.3.1 10-A：Arm IK 初始化幂等性与活动状态保持

* **模块归属**：10-A
* **状态**：`AUDIT_PENDING — NOT CONFIRMED`
* **源码**：`src/rig/arm_ik.py` (`setup_arm_ik()`, `reset_arm_ik()`)
* **关联调用**：`src/motion/whole_body_controller.py` (`WholeBodyController.__init__()`)
* **静态观察**：
  - `setup_arm_ik()` 的文档描述为幂等配置。
  - 其当前实现会重设 HandIK / ElbowPole 控制器的中立位置。
  - 其当前实现会移除并重新创建 IK / COPY_ROTATION 约束。
  - `WholeBodyController.__init__()` 每次构造都会调用 `setup_arm_ik(..., initial_influence=0.0)`。
* **需要真实验证**：
  - 对已经配置的 Armature 重复调用 `setup_arm_ik()`，是否会重置活动中的 HandIK 目标。
  - 是否会重置 ElbowPole 目标。
  - 是否会破坏当前 Influence。
  - 是否会改变活动约束的实际求值状态。
  - 是否会影响正在执行的 FK / IK 过渡。
  - 重建 WBC 是否会意外重置活动中的手部目标。
  - 约束对象被重新创建后，其他引用者是否会受到影响。
* **预期合同**：
  - 配置初始化与显式重置必须是两个不同操作。
  - 重复初始化不得悄悄覆盖有效运行状态。
  - 只有显式 Reset 才允许重置目标和 Influence。
  - 初始化、重复调用和重置均必须具备可测试的状态不变量。
  - 不得仅凭函数名或注释判定幂等性成立。

#### 10.3.2 10-A：有效父级矩阵与世界空间反解

* **模块归属**：10-A
* **状态**：`AUDIT_PENDING — STATIC CONTRACT MISMATCH OBSERVED`
* **源码**：`src/rig/arm_ik.py` (`set_hand_ik_target()`)
* **静态观察**：
  - 当前控制器位置转换使用：`ik_obj.parent.matrix_world.inverted() @ applied`。
  - Pole 位置转换也使用父级世界矩阵的逆矩阵。
  - 手部旋转转换同样基于：`ik_obj.parent.matrix_world.to_3x3().inverted()`。
  - 这些路径没有显式把 `matrix_parent_inverse` 纳入有效父级变换。
* **正确的矩阵合同与真实验证**：
  - 单位父级逆矩阵。
  - 非单位父级逆矩阵。
  - 父级旋转。
  - 正均匀缩放。
  - 非均匀缩放。
  - 剪切。
  - 镜像反射。
  - 奇异变换。
  - 世界位置、世界旋转和 Pole 三条路径的一致性。
* **预期合同**：
  - 位置、旋转、Pole 必须统一使用有效父级矩阵。
  - 必须复用 09-B 已经明确的矩阵数学支持域和拒绝策略。
  - 禁止自行复制出另一套不一致的数学阈值。

#### 10.3.3 10-B：手部 IK 输入预验证与失败原子性

* **模块归属**：10-B
* **状态**：`AUDIT_PENDING — STATIC VALIDATION GAP OBSERVED`
* **源码**：`src/rig/arm_ik.py` (`set_hand_ik_target()`, `set_arm_ik_influence()`, `setup_arm_ik()`)
* **静态观察**：
  - 当前 `set_hand_ik_target()` 在完整输入验证之前会调用预弯逻辑并更新场景。
  - 后续依次修改：HandIK 位置、HandIK 旋转、ElbowPole 位置、IK Influence、Hand Rotation Influence。
  - 当前函数没有与 09-B 解锁事务等价的完整手臂状态恢复合同。
* **必须验证**：
  - XYZ 缺少分量。
  - XYZ 含 NaN / Inf。
  - Rotation 含 NaN / Inf。
  - Pole 含 NaN / Inf。
  - Influence 含 NaN / Inf。
  - Influence 小于 0 或大于 1。
  - 目标转换中途注入异常。
  - 控制器写入后注入异常。
  - 场景更新后注入异常。
  - 状态读取失败。
* **预期合同**：
  - 输入必须先完整验证，再允许任何场景写入。
  - 非有限值必须拒绝。
  - Influence 必须严格位于 `[0, 1]`。
  - 非法输入不得通过截断、默认值或静默回退掩盖。
  - 写入失败必须恢复原控制器、必要的骨骼姿态和约束 Influence。
  - 回滚后必须逐项验证状态恢复。
  - 手臂快照与回滚必须具有唯一实现归属，不得让 Rig 与 WBC 分别复制一套事务机制。

#### 10.3.4 10-B / 10-C：Influence 与 WBC 权重语义一致性

* **模块归属**：10-B、10-C
* **状态**：`AUDIT_PENDING — STATIC CONTRACT MISMATCH TO VERIFY`
* **源码**：`src/rig/arm_ik.py`、`src/motion/whole_body_controller.py`
* **静态观察**：
  - Rig API 当前使用：`max(0.0, min(1.0, float(influence)))`。
  - WBC 通过 `EndEffectorTarget.weight` 管理手部目标权重。
* **必须验证**：
  - NaN / Inf 在不同入口中的行为是否一致。
  - 超出 `[0, 1]` 的值是否会产生不同结果。
  - 反馈中的权重是否和真实约束 Influence 一致。
  - 权重为 0 时是否正确关闭 IK。
  - 左右权重是否完全独立。
  - 不同目标调用顺序是否会遗留上一帧 Influence。
* **预期合同**：
  - 所有输入入口使用相同的 `[0, 1]` 语义。
  - 非有限和越界值拒绝。
  - 实际应用权重必须被真实反馈。
  - 不允许反馈报告值与实际约束状态不一致。

#### 10.3.5 10-C：PlannedHandTarget 到 WBC 的数据丢失

* **模块归属**：10-C
* **状态**：`VERIFIED — 10-C SCOPE — MERGED TO MASTER`（原状态为历史静态字段缺口，现已实现并通过集成复验；不新增 Finding）。
* **源码**：
  - `src/motion/kinematic_bridge.py` (`PlannedHandTarget`, `KinematicPlannedPose`, `convert_planned_pose_to_wbc_targets()`)
  - `src/motion/whole_body_controller.py` (`EndEffectorTarget`, `WholeBodyControlTargets`)
* **历史静态观察（10-C 修复前）**：
  - WBC 已有手部 Pole Hint 和 Reach Clamp 相关字段及接口。
  - 当时 `PlannedHandTarget` 没有完整对应字段。
  - 当时 Bridge 转换过程没有无损传递手部 Pole Hint 和独立 Reach Clamp 参数的完整路径。
* **原验证要求（保留合同）**：
  - 规划层能否表达左右肘 Pole Hint。
  - 规划层能否表达左右手各自的 Reach Clamp 策略。
  - Bridge 是否完整传递这些值。
  - WBC 是否确实消费对应字段。
  - 缺失字段时是否会出现默认值覆盖或信息损失。
* **预期合同**：
  - 规划层、Bridge、WBC、Rig 的目标数据必须无损传递。
  - 新增字段应采用向后兼容的字段追加方式，不得破坏已有位置参数和历史构造调用。
* **当前证据**：PlannedHandTarget 末尾追加 `pole_hint_world_xyz=None` 与 `clamp_reach=True`，保留历史构造兼容；`convert_planned_pose_to_wbc_targets()` 对左右手独立传递字段、仲裁 FK/IK，接触意图独立。`KinematicBridgeExecutor.execute_frame()` 在启用 ROM 截断且 WBC 报告 ROM 违反时，更新场景后调用 `_reconcile_post_rom_feedback()`，从同一最终姿态重算四末端反馈并生成独立结果对象，保留原 ROM 诊断、不将失败变为成功；不修改 WBC/Rig 事务归属。 10-C 专项 A/B/C/D 分别 10/10、15/15、6/6、7/7（合计 38/38 PASS），历史 Bridge 兼容回归 14/14 PASS，累计执行 52/52 PASS；各组退出码为 0。证据：`docs/evidence/10-c-integration/`（`revalidation_manifest.json`、`source_blob_verification.json`、`execution_provenance.json` 及各组原始结果/日志）。

#### 10.3.6 10-D：生产动作上肢轨迹仍依附于下肢步态

* **模块归属**：10-D
* **状态**：`DESIGN_LIMITATION — ROUTE ACCEPTED, IMPLEMENTATION PENDING`
* **源码重点**：`src/motion/terrain_walk.py`（其他历史 MotionAction 保持独立回归检查）
* **静态观察**：
  - `TerrainWalkAction` 当前左右上臂、前臂的 FK 姿态仍由步态相位和经验性正弦函数驱动。
  - 当前动作层大部分手部规划目标处于 `enabled=False` 的 FK 模式。
  - 这表明现有 Arm IK API 已经存在，但不能仅凭 API 存在就宣称生产动作具备完整独立上肢运动能力。
  - Task 10 必须建立独立的上肢运动目标路径。
* **必须验证**：
  - 上肢目标是否可以独立于下肢 gait phase。
  - 左右手是否可以独立设置运动进度。
  - FK / IK 是否可以独立切换。
  - 是否通过现有 Bridge / WBC 完成实际写入。
  - TerrainWalk 的经验性正弦摆臂是否已经被独立轨迹职责取代。
  - 原有根运动、落脚点、脚部接触和地形连续性是否保持。
* **保护要求**：
  - 不得整体破坏 Walk、Run、SprintStart、SprintBrake、TerrainWalk 的历史能力。
  - 不得新建第二套 MotionAction 调度系统。

#### 10.3.7 10-C：手部目标位置和姿态语义

* **模块归属**：10-C
* **状态**：`INTERFACE SEMANTICS — FROZEN`（10-C 接口语义已冻结；后续沿用，不表示指尖控制已实现）。
* **现有代码实际使用的目标定义**：
  - 位置：`Wrist World Position`。
  - 姿态：`Hand Bone World Orientation`。
* **依据包括**：
  - `set_hand_ik_target()` 的 Wrist Position 输入定义。
  - `get_arm_ik_state()` 的 `wrist_world`。
  - WBC 手部位置反馈使用的腕部实际位置。
  - Bridge ContactModel 对应的手部骨骼头部位置。
* **锁定要求**：
  - Task 10 必须继续使用统一语义。
  - 不得把当前手部 IK 描述为指尖世界空间控制。
  - 未来若需要指尖定位，必须另行定义局部锚点及几何偏移，不属于当前已实现能力。

#### 10.3.8 10-C / 10-D：原生 IK 限制与 Joint ROM 边界差异

* **模块归属**：10-C、10-D
* **状态**：`BOUNDARY MISMATCH OBSERVED — 10-C POST-ROM BRIDGE FEEDBACK VERIFIED; REMAINING BOUNDARY CHECKS NOT CLOSED`
* **源码**：
  - `src/rig/arm_ik.py`
  - `src/motion/joint_limits.py`
  - `src/motion/whole_body_controller.py`
* **静态观察**：
  - 原生 Blender Arm IK 肘部 X 轴约束与 JointModel 肘部 ROM 两者边界不完全相同。
* **必须测试**：
  - 145° 附近。
  - 145° 至 150°。
  - 150° 边界。
  - 超过 150° 的请求。
  - IK 可以求解但 ROM 不接受的姿态。
  - ROM 截断后的真实手腕目标误差。
* **预期保证**：
  - IK 的目标到达状态不能覆盖 ROM 的不合规结果。
  - ROM 截断后的实际目标误差必须真实反馈。
  - 不得在未验证前擅自修改 09-B 或当前 JointModel 的其他边界。
* **10-C 验收边界**：Group D 7/7 验证 Bridge 最终姿态反馈同步、ROM 诊断保留和失败传播等；不宣称 145°/150° 全边界专项均已验证，不修改 Rig/ROM 角度合同，也不提前验收 10-D 或 Task 12。

### 10.4 CoM 历史回归 Test 8

源码：`tests/verify_task6fb_rigid_link.py`，Test 8。

历史 `PROJECT_STATE.md` 曾记录：

- FootIK 世界空间化以后，旧测试对 Root 平移的假设出现冲突。
- `verify_task6fb_rigid_link.py` Test 8 曾被报告失败。
- 相关 `verify_task6gb_body_inertia.py` Test 13、`verify_task6gc_contact_model.py` Test 15 和旧 Bridge 测试也曾出现级联失败记录。

当前源文件仍保留 Test 8 的 Root 世界平移实验。

必须重新核验该历史用例在当前实际合同下的有效性。未重新执行前，状态是 `HISTORICAL FAILURE EVIDENCE — RECHECK REQUIRED`，不能声明已修复或仍然失败。

### 10.5 ContactModel 查询与内部状态更新边界

源码：`src/motion/contact_model.py`

需区分：

- 对 Blender 骨骼和控制器的写入；
- 对 ContactRecord 的内部合规结果写入；
- 对跨帧接触生命周期状态的更新。

不得把“没有写入骨架”误称为“完全没有状态副作用”。

## 11. 设计限制和未验证项目

以下内容必须与代码缺陷分开记录。

| ID | 类型 | 内容 | 当前处理 |
|---|---|---|---|
| LIMIT-01 | DESIGN_LIMITATION | 当前走廊导航存在固定 X 方向与双向 Y 行进的范围限制 | 保留为现有设计范围 |
| LIMIT-02 | DESIGN_LIMITATION | 当前 FK 摆臂仍含经验性正弦运动 | 纳入节点 10 的解耦目标，不得提前称为独立上肢控制 |
| LIMIT-03 | DESIGN_LIMITATION | IK 可达域截断尚不等同于全身主动降低或重规划 | 不得未经决策自动分配修复任务 |
| UNVERIFIED-01 | UNVERIFIED | 全身四点接触解算稳定性 | 保持未验证，不能宣称通过 |
| UNVERIFIED-02 | UNVERIFIED | 极端负高程（大落差跳跃/坠落）下的插值连续性；尚未在大落差（>0.8m）瞬时断崖下完成数值平滑与冲击吸收验证 | 保持未验证，不能宣称通过 |

设计限制不自动转化为 Finding。

未验证项也不等于已确认缺陷。

## 12. 任务编号恢复纪律

当前 PKG-5 正式节点：

- 08 Rig：已完成。
- 09-A：Lower-Limb Ground × Reach，已完成。
- 09-B：Lower-Limb World Rotation 与控制器生命周期合同，已完成；最近补强节点为 `09-B-4`。
- 10：Upper-Limb IK/FK，已完成（`COMPLETED`：10-A 已归档；10-B `c45a40c`；10-C `f2501ddc`；10-D `824c52ec` / `7f14ff72`）。
- 11：FootLock，已完成并合入主干（`COMPLETED — OWNER ACCEPTED — MERGED TO MASTER`，`added88a7e` / `07aec5d8`，`FIND-R3-03`、`FIND-R3-04` 正式关闭）。
- 12：PKG-5 综合闭环与联合验收（**`COMPLETED — OWNER ACCEPTED — MERGED TO MASTER`**，`12-A/B/C/D COMPLETED`、`12-D BUG-01 CLOSED`、`eee276b39d` / `90f4628a0c` / `e15d342b80` / `d1645452`）；Task 7B-1：COMPLETED — OWNER ACCEPTED — MERGED TO MASTER（fcb35bd5）；Task 7B-2：COMPLETED — OWNER ACCEPTED — MERGED TO MASTER（a92280bb，T01–T14 全部通过，BUG-01、BUG-02 CLOSED）；`Task 7B-3`：`COMPLETED — OWNER ACCEPTED — MERGED TO MASTER`（20/20 PASS，`d9862ada`）；`Task 7B-4`：`COMPLETED — OWNER ACCEPTED — MERGED TO MASTER`。Phase 7B 已收归 `master`。`Phase 7C` 五节点划分已获负责人批准。`Task 7C-1`：`SPECIALIZED VERIFIED — OWNER ACCEPTED`，Blender 5.1.1 专项 T01–T12 全部通过（12 PASS / 0 FAIL / 0 ERROR / 0 SKIP / 0 NOT_RUN，退出码 0），冻结生产提交 `9311cfef22ac8c8651d97bcd9d00dca41dbb57fa`，证据提交 `7820fe9aec9d9831ec986ec2e3558777e48c7dc8`，证据目录 `docs/evidence/7c-1/verification/`。缓存导致的证据交付阻塞已完成完整性复核，不登记生产 BUG。`Task 7C-2`：`SPECIALIZED VERIFIED — OWNER ACCEPTED`，Blender 5.1.1 专项 T01–T16 全部通过（16 PASS / 0 FAIL / 0 ERROR / 0 SKIP / 0 NOT_RUN，退出码 0），`BUG-01 CLOSED`。冻结生产提交 `51ea7a61a9e0fe86569649b2bef0da5592e8eefb`，证据提交 `b8564d64f47567084b714ec955cb5e203953b224`，证据目录 `docs/evidence/7c-2/verification/`。有效接触至单边受力约束转换已通过专项验收；有效 GRASP 仍明确拒绝，不宣称已实现双边抓握动力学。`Task 7C-3`：`SPECIALIZED VERIFIED — OWNER ACCEPTED`，Blender 5.1.1 专项 T01–T20 全部通过（20 PASS / 0 FAIL / 0 ERROR / 0 SKIP / 0 NOT_RUN，退出码 0），冻结生产提交 `51aa68f5ad53d09efa202e207509cffe141b7831`，证据提交 `36c816f215d9d2a7f5aa9a8068ea9eb2034d3101`，证据目录 `docs/evidence/7c-3/verification/`。完整 SE(3) 候选运动目标及数学准入合同已通过专项验收。7C-1 至7C-3累计专项48/48 PASS。`Task 7C-4`：`COMPLETED — OWNER ACCEPTED`，冻结生产提交 `0082b3d775cb14b61d724432a71c98f3c02a2f16`，专项 T01–T30 全部通过（30/30 PASS），FIX-1 BUG-01、BUG-02、BUG-03 CLOSED。完整Root四元数姿态、ROOT_LOCAL三维映射、真实接触几何、白盒无摩擦单边接触、唯一生产链动力学接入及实际人体反馈均已通过验收。`Task 7C-5`：`COMPLETED — OWNER ACCEPTED`。Blender 5.1.1（Build Hash `b70da489d7f4`）全部 G01–G23 最终通过：7C联合专项78/78，7B联合专项46/46，独立历史合同47/47，FootLock 38/38，WBC 20/20，Bridge 19/19，遥测所有权17/17，连续动作3/3，独立进程重开2/2；四级统一回归 quick 19/19、physics 27/27、motion 12/12、full 42/42。专项及独立历史合同合计270项，四级回归100套次，分别统计；最终全部必要测试通过，FAIL/ERROR/SKIP/NOT_RUN均为0。第一轮T05测试初始条件BUG-01 CLOSED；第二轮G19启动封装错误已纠正，不登记生产BUG。三轮原始证据完整保留，目录 `docs/evidence/7c-5/final_acceptance/`、`docs/evidence/7c-5/final_acceptance_round2/`、`docs/evidence/7c-5/final_acceptance_round3/`；证据提交 `46f12fd30f10132b03648c7c91d38b99f6bfe982`、`4e18b0adb27f201886e8c55d40e09af8f03a383d`、`6d60bd58089598771a53fb59068ce5c0e3c6d12e`。原始404份output资产及训练场SHA-256保持不变。Phase 7C五节点全部完成并获负责人批准收归master，实际收归状态以Git引用核验为准。Phase 7D多关节动态协调已完成阶段级独立架构审计，五节点划分获项目负责人批准。7D-1负责广义姿态与真实关节空间数据合同；7D-2负责关节至分段运动及全身CoM微分映射；7D-3负责关节动量映射与整体/内部运动分解；7D-4负责约束下多关节协调及唯一生产链接入；7D-5负责真实连续动态协调及独立Blender场景验收。优先复用现有骨架、质量模型、运动学、惯性、ROM、IK/FK、Bridge、WBC及动力学求解器，仅对经独立审计确认的必要能力缺口进行最小补充。7D-1至7D-4逐节点实施并接受静态审查，不逐节点执行专项测试；全部专项脚本及7D-5验收脚本准备完成并经静态审查后，集中执行7D-1至7D-4专项、独立外部测试、对抗测试及四级统一回归。7D-5真实场景验证单独启动Blender执行，不纳入四级统一回归，不重复计数。Task 7D-1已完成实施及独立静态审查，冻结提交71e5e9ad29b6e6e08be42478bc9682214dc34a64，BUG-01代码修复完成，18项专项测试待最终集中执行。Task 7D-2已完成实施及独立静态审查，冻结提交4260a7cfdd405c7a13c76a9377dc25ea92124b31，BUG-01代码修复完成，12项专项测试待最终集中执行。Task 7D-3已完成实施及独立静态审查，冻结提交f2a6d86e4bc1be2c5ae578f288ab0cd1c08b2464，12项专项测试待最终集中执行。历史状态记录：7D-4 当时处于收尾阶段，控制权依赖审计中。7D-5 为 `FROZEN`，尚未正式进入。数学对照实验当时暂停，此前有限人体迭代修正 TASK 已撤销，当时未授权任何 BUG 代码修复。AUTOMATED_PASS不等于人工视觉验收；不得宣称完整多关节动力学、双边抓握动力学、摩擦动力学或连续跑酷已经实现。

09-B-4 是当前已接受的最新补强节点，不得自动衍生 09-B-5。

不得因为模块数量多而自动创造新的任务号。

在目前已核验的路线图、决策记录和仓库搜索结果中，没有找到能够证明 13、14、15 正式定义的权威资料。

因此：

- 13、14、15 当前标记为 `UNRECOVERED / PENDING EVIDENCE`。
- 不得把它们擅自分配给 WBC、CoM、IK 或 FK。
- 不得因为模块数量多而自动创造新的任务号。
- 后续只有找到真实决策记录、历史任务卡、提交记录或明确授权证据，才可以恢复正式定义。

## 13. 验收与证据规则

所有 Finding 状态变更必须具有可追溯证据：

- 代码位置和真实符号。
- 复现条件。
- 实际行为与预期合同。
- 关联测试。
- 实际执行命令。
- 执行返回码。
- 输出日志。
- 必要时真实 Blender 视觉验收证据。
- 修复提交 SHA。

必须区分：

- `IMPLEMENTED`
- `EXECUTED_NOT_FULLY_VERIFIED`
- `VERIFIED`
- `UNRESOLVED`
- `KNOWN_DEFECT`
- `UNVERIFIED`

不得使用“已经修好”“已完成”替代实际验证记录。

单模块通过不等于跨模块通过。

自动化测试通过不等于 Blender 视觉验收通过。

未实际执行的测试，不得记录为 PASS。

## 第三项数学联合实现的历史追溯审计记录

当前分支：
task/solver-stability-third-joint

审计基线：
5efdfb4cb1fdfa83ceab8b29802647e273d3a790

原始冻结基线：
587ae8bc360412644f547861cc31d6b78b21b073

### 审计结果登记

严格区分以下类别：

A. 已解决且当前实现保留的问题。
B. 历史实现遗失、迁移或调用接口问题。
C. 尚未解决的数学组合与数值实现问题。
D. 尚无实际运行证据的风险。

### A 类：

1. SVD 完整有效空间与零空间联合求解。
2. 残差可行域取代强制残差归零。
3. 独立约束余量管理。
4. SO(3) 有限旋转及解析导数。
5. 约束法向与切向的联合搜索表达。
6. 有限构型重新线性化。

上述内容保留。
静态实现存在不代表完整动态验收通过。

### B 类：

1. 历史数值尺度处理与优化器精度设置
   未完整迁入当前联合后端。

2. 历史内部数值裕量处理未完整迁入。
   数值计算精度与物理验收容差必须独立。

3. 初始候选选择发生退化。
   LP 可行性筛选返回的任意顶点
   不应直接替代原有运动目标解。

4. Root/Pelvis 二阶混合修正的步长关系
   在联合迁移后发生变化。

   历史 FIX1：

       ΔQ(α) = α d1 + α² d2

   当前实现：

       ΔQ(α) = α d

   不得将两者直接认定为数学等价。

5. 历史 FIX3 在二次求解失败时，
   保留第一次有效搜索方向。

   当前 experimental_joint_constraints.py
   search_direction() 在二次求解失败时
   直接丢弃第一次方向。

6. 独立参考构型的求解调用关系发生变化。

   历史 FIX3：

       if initializing or reference_only:
           return fix1_search_direction(...)

   当前初始化、独立参考重建及实际协调
   均进入新联合数值后端。

   当前实际失败发生于独立参考重建，
   尚未进入真实动力学联合协调。

B 类问题优先复用及恢复历史有效实现。
不重新立项研究已经解决的数学问题。

历史实现与现行约束关系存在冲突时，
必须保留现行合法域，不允许盲目复制旧代码。

### C 类：

1. Phase I 恢复方向缺少运动目标约束。

   当前仅优化最大归一化超界量：

       min s

   相同恢复效果下存在大量不同运动方向。

   后续候选处理关系：

       第一层：最小化恢复超界量。
       第二层：在第一层结果下优化原有运动目标。

   尚未完成完整执行链验证。

2. Root/Pelvis 二阶混合修正
   与残差可行域的联合一致性。

   当前第二次求解使用第一次方向产生的混合项，
   但最终返回方向可能已经变化。

   尚未确认二阶模型与最终方向的一致性。

   不重新定义第二项 BOX，
   不重新研究已经验证的 Root/Pelvis 基础公式。

3. EMD 近退化方向及有限残差恢复。

   历史受控实验采用：

       r_j = A_j δq_j

   最新实验采用实际有限构型残差差值。

   两种输入关系并非严格等价。

   近退化方向是否产生异常放大尚待验证，
   不提前登记为已证实的运行故障。

### D 类：

1. 当前联合代码尚无完整动态速度约束运行证据。
2. 当前联合代码尚无 EMD 实际介入运行证据。
3. 固定折半搜索的长时稳定性尚未验证。
4. 合法域内单次软目标协调的充分性尚未验证。
5. 独立参考构型受实际 BOX 影响的长期效果尚未验证。
6. 脊柱持续增长原因尚未确定。

D 类不自动转为新数学修复任务。

### 历史证据登记

保留以下证据及对应结论：

Root-Pelvis-FIX1-results.zip

    Q04：7/7 帧通过。
    第二项历史短区间运行证据。

Third-Joint-results.zip

    12 组实验均于第二帧失败。

Third-Joint-FIX2-results.zip

    Q01 自然运动及 λ=0.25、1、4、16
    四组受控实验完整通过。
    Q04 未通过。

Third-Joint-FIX3-60s-results.zip

    仅初始化帧成功提交。
    第二帧实验速度域失败。
    不证明完整非线性问题无解。

Third-Joint-60s-preflight-evidence.zip

    离线重建模型证据。
    不等价于完整 Blender 生产执行链验证。

残差可行域联合离线实验：

    Q01：11/11 连续区间通过。
    Q04：6/6 连续区间通过。

    使用重建人体模型及历史动力学目标。
    数值比较精度与生产严格验收不同。

    不宣称完成真实 WBC 联合验收。

Third-Joint-Commit-60s-results.zip
Third-Joint-F2-Diagnostic-results.zip

    独立参考构型第二帧重建失败。
    未进入实际动力学联合协调。

Third-Joint-F2-NumericFix-results.zip

    初始化通过。
    第二帧接受一次有限构型修正后停止。

    左脚锚点残差：
        0.0255605 m → 0.0125433 m

    右脚端点残差：
        0.0405646 m → 0.0202200 m

    Phase I 搜索方向范数：
        46.913889

    原约束优化方向范数：
        0.941851

    数值问题尚未完全解决。

NumericFix2：

    仅有原始矩阵离线复算证据。
    尚未执行完整 Blender 验证。

所有证据不得混淆实验版本、运行范围、
数值精度及实际执行结果。

## 求解器稳定性数学研究·第三项暂定数学方案

状态：

PROVISIONALLY SELECTED
INTEGRATED VALIDATION PENDING
NOT ADMITTED TO PRODUCTION

第三项暂定采用以下五项数学机制。

### 3.1 全局动态约束

方向选择性归属于全局动态约束内部。

所有约束具有独立所属对象、物理类型、
容量、占用量及剩余裕量。

    M_i = C_i - g_i

跨帧关系：

    M_i,next = M_i,current + ΔC_i - Δg_i

固定容量时：

    M_i,next = M_i,current - Δg_i

速度、角速度、ROM、角动量及其他物理约束
各自独立管理。

禁止余量转移、共享、兑换及抵消。

全身协调允许重新分配运动需求，
但不允许修改约束余量所有权。

速度变化不得解释为绝对速度的逐帧累加。

速度标定仅获实验使用授权：

    production_limits_admitted: false

不得解释为正式人体生理速度极限。

### 3.2 EMD

采用条件触发的局部异常纠偏软残差。

    r_j = A_j δq_j

单轴局部恢复关系：

    c_j = -(A_j^T r_j) / (A_j^T A_j)

联合软目标：

    L = L_reference
        + Σ λ_j ||S_j ΔQ - c_j||²

上述公式中的局部残差、变量和权重
必须使用一致的坐标与尺度。

EMD 不负责正常运动的普遍抑制。

只有明确归因的异常才允许介入。

EMD 不直接驱动人体或骨骼，
不绕过全身协调器及 WBC，
不扩大物理约束容量。

当前自然异常归因机制尚未审定。

λ = 0.25、1、4、16
保留为实验配置，不冻结生产默认值。

### 3.3 SO(3) 旋转对数映射

有限旋转关系：

    R_next = R_current Exp([Δθ]×)

局部角速度：

    ω_local = Log(R_source^T R_candidate)^vee / dt

世界角速度：

    ω_world = Log(R_candidate R_source^T)^vee / dt

对应左、右扰动分别使用
SO(3) 左雅可比、右雅可比及其逆。

保留现有解剖关节参数化，
不得将有限三维旋转直接退化为欧拉角相减。

### 3.4 向量正交分解

对于独立约束：

    a_i^T y <= M_i

定义非零约束法向：

    n_i = a_i / ||a_i||

正交分解：

    y_parallel = n_i n_i^T y

    y_perpendicular = (I - n_i n_i^T)y

其中：

    n_i^T y > 0：消耗余量。
    n_i^T y < 0：释放余量。
    n_i^T y = 0：一阶切向运动。

保留多个独立约束的联合可行性。

不得通过顺序投影破坏其他约束。
不得因单方向饱和而锁定整个关节。

一阶切向合法不代表有限构型必然合法。

### 3.5 SVD 奇异值分解

加权雅可比：

    A = D^(-1) J W^(-1)

奇异值分解：

    A = U Σ V^T

有效空间与零空间：

    ΔQ = W^(-1)(V_r a + Z b)

a、b 均为待求变量。

不得固定有效空间为强制残差归零解，
再仅在零空间内寻找合法运动。

使用完整原始雅可比进行约束评价，
不得将被截断的小奇异值方向
直接视为严格物理零空间。

### 残差可行域

残差可行域属于第三项求解关系修正，
不登记为第六项独立运动机制。

原有强制归零目标：

    J ΔQ = -F

替换为独立残差可行域：

    R_i = {Q : ||F_i(Q)|| <= ε_i}

线性化关系：

    ||F_i + J_i ΔQ|| <= ε_i

恢复超界量：

    e_i = max(0, ||F_i|| / ε_i - 1)

各残差分别维护合法域。

不要求每一帧消除全部物理残差。

已处于可行域内的残差
不得继续触发无意义的强制归零恢复。

保留原有全部物理容差。

数学中间状态允许暂时不可行，
实际提交人体状态必须合法。

目标是满足独立物理约束，
并使连续运动保持合理的跨帧稳定性。

不把单帧残差合法直接解释为跨帧稳定性证明。

### 冻结边界

第三项数学方案为暂定采用，
不是正式生产验收通过。

不处理：

    VB
    耗散
    内部反向补偿
    脊柱专项修正

不改变第二项 Root/Pelvis BOX 定义。

不修改骨架、ROM、质量、惯性及接触物理。

不修改 WBC、Bridge、Tracker 的职责边界。

不修改最终物理容差。

后续处理纪律：

    老问题优先恢复历史实现。
    接口问题只补齐接口。
    迁移遗失只补齐遗失内容。
    联合冲突仅处理发生冲突的数学关系。
    只有真正的新问题才重新进行数学研究。

---

## 2026-12-08 第三项数学联合研究阶段性进展

### 当前状态

- PROVISIONALLY SELECTED
- INTEGRATED VALIDATION PENDING
- NOT ADMITTED TO PRODUCTION

当前源码基线：



`dd9a2e54db34d74a7bd39df993cbdb5250a55f4e`



第三项继续负责跨帧运动的数值稳定性、异常运动恢复及联合约束下的连续收敛。

### 原始五项数学机制

以下五项继续保留：

1. 全局动态约束及其内部方向选择性。
2. EMD 条件触发的局部异常运动等效恢复。
3. SO(3) 旋转对数映射。
4. 向量正交分解。
5. SVD 奇异值分解。

后续数学研究不得丢弃上述机制，不得将 EMD 扩展为独立人体控制器，不得剥夺全身协调器对 Root/Pelvis 的控制职责。



独立残差可行域、完整有效空间与零空间联合优化、有限构型重新线性化等均属于第三项内部数学关系，不新增独立运动机制编号。

### B 类及 C 类当前状态

B-1 至 B-6 的历史实现恢复已完成源码实施与阶段性静态审计。



对应提交：



`3e7f433c4dc6534a70d74d85b9a6206ce78d62bd`



`dd9a2e54db34d74a7bd39df993cbdb5250a55f4e`



C-1 已实现 Phase I 分层恢复优化：



第一优先级：
```
min s
```

第二优先级：
```
min 0.5 ||P x - t||²
```

第二优先级不得扩大第一阶段取得的恢复超界量。



实际恢复阶段保留加权最小范数目标，不提前介入普通运动参考追踪及 EMD 目标。



后续离线复算发现其候选选择和失败回退机制仍存在数值稳定性问题，因此不宣称 C-1 已完成运行验收。



C-2、C-3 均未正式实施到当前仓库。



B 类仍为六项，C 类仍为三项。

### C-2：剩余可行域下的最小二阶修正

保留第二项 Root/Pelvis 已有混合修正公式：
```
C(d1) = (Jl(phi) d1_root) × (Rp d1_pelvis)
```

保留历史步长关系：
```
ΔQ(alpha) = alpha d1 + alpha² d2
```

在完整步长下构造：
```ini
b_i = F_i + J_i d1 + C_i(d1)
```

二阶修正目标：
```
min 0.5 ||W d2||²
```

约束：
```r
||b_i + J_i d2|| <= epsilon_i

a_k^T d2 <= M_k - a_k^T d1
```

每条约束独立管理其剩余容量。



不强制抵消全部二阶混合项。当零二阶修正已经满足联合约束时，零修正为最小范数最优解。



缩短步长后的完整有限候选必须重新评价，不得将完整步长下的线性合法性直接解释为其他步长下的有限构型合法性。



保留第一有效方向及有限构型复查机制。



该方案尚待实际动态运行验证，不修改第二项 BOX 定义。

### C-3：不确定异常输入下的鲁棒有限响应反演

原有单轴 EMD 线性恢复关系：
```r
c = -(a^T r) / (a^T a)
```

当有限异常响应存在非线性余项 h 时：
```ini
r = a delta + h

c = -delta - (a^T h) / ||a||²
```

近退化方向可能放大有限响应误差。



研究方案采用：
```r
G(c) = D^(-1)[F(Qa + c e_j) - F(Qa)]
```

当异常位移具有独立可信证据时，可使用已归因异常的逆向恢复区间。



当异常位移不可信时，不得使用该输入决定恢复方向及搜索范围。



基于现有构型坐标域、有限响应及经过验证的不确定性范围，构造恢复候选集合：
```ini
C = {c ∈ Omega_j : ||r_observed + G(c)|| <= rho}
```

结合 SO(3)、正交分解及 SVD 分析响应可辨识性。



在独立异常归因成立、恢复方向能够确定的情况下，研究最小必要恢复：
```r
min 0.5 ||W_j c||², c ∈ C
```

不得将无法解释的残差直接归因到该关节。



不确定性范围 rho 尚未完成自然异常环境标定。



EMD 只提供局部附加软残差，不直接写入人体状态。

### C2C3 沙盒运行证据

证据文件：



`Third-Joint-C2C3-results.zip`



运行时间：53.171 秒，未超时。



A/Q01、B/Q01、A/Q04、B/Q04 四组均失败。



四组均完成第1帧初始化及状态提交，进入第2帧实际动态联合求解后停止。



实际协调迭代次数均为0。



Q01：
```
左右足底锚点残差：9.822850684714375e-5 m
未报告速度超界
optimizer_not_converged
```

Q04：
```
linearized_infeasible
```

不得将上述结果解释为 C-2 或 C-3 导致的失败。



C-2 未获得实际执行机会。



C-3 已完成受控局部有限响应探测，并在可信异常、错误位移方向、幅度夸大及错误归因等场景中取得部分正向证据。



但尚未完成自然异常归因及完整动态 EMD 介入验证。

### 历史求解器与当前求解器的行为退化

历史 FIX2 和当前 C2C3 沙盒使用的速度容量数据一致。



历史实验与当前实验的第2帧初始残差具有高度相近的量级。



历史求解器能够执行逐步有限构型恢复，当前联合数值后端却在第一次搜索时未返回可用方向。



历史求解器和当前求解器的数学实现不同，不能直接将历史运行通过作为当前实现的验收证据。



当前重点调查联合求解迁移中的恢复能力退化，不重新否定已经验证的全部人体数学。

### 离线连续输入高压复算

证据：



`PA-boundary-offline-replay.jsonl`



`PA-boundary-offline-fine-replay.jsonl`



使用历史 F2 NumericFix 第二帧独立参考重建矩阵，冻结雅可比及线性约束，连续改变残差输入。



完成32次粗粒度复算及11次高精度复算。



观察到连续输入下求解方向范数由约0.140416突变至46.904625，放大约334倍，并存在无方向返回情况。



复现归一化线性约束余量约1e-17至1e-16量级的负值导致候选被拒绝。



历史矩阵中的相关边界问题主要集中于 ROM 约束行。



该实验属于历史矩阵离线回放，不是当前真实动态帧间高压实验，不包含当前实际动态速度约束。



不得据此宣称当前 Q01、Q04 的全部失败根因已经确定。

### 零空间审计及非必要运动清理

历史矩阵具有57个广义求解坐标，有效空间维数9，数值零空间维数48。



检查未发现显著的零空间正交性错误或有效空间污染。



残差零空间并非全部约束的自由空间。



直接删除零空间分量会使原本合法的候选违反 ROM。



保留：
```ini
x = x_r + Zz
```

研究在固定有效空间分量的条件下，对零空间进行最小必要运动优化：
```
min 0.5 ||z||²

RZz <= M - Rx_r
```

实际候选仍须使用完整原始雅可比及全部约束复查，不能将数值零空间视为严格物理零空间。



历史离线实验观察到：
```
原始异常零空间范数：约46.904415
最小范数优化后：约0.000852
```

有效空间恢复方向基本保持，归一化残差变化约7.42e-13。



另一组复算仍存在微小边界拒绝，故尚未完成联合验收。



不得锁死零空间，不得统一比例缩减零空间，不得破坏正常的约束协调及运动表达能力。

### 当前集中待处理的数学及实现问题

以下问题归属于第三项既有机制及 B、C 类范围，不另立编号：

- ROM 等线性约束的浮点边界处理。
- 后端与协调器数学候选检查的数值语义一致性。
- LP 外包络任意顶点引入非必要运动。
- Phase I 遗漏可独立检查的零方向恢复初值。
- Phase I 次级运动目标优化失败后的候选回退。
- 原始问题状态与恢复问题状态的诊断区分。
- 联合约束下非必要零空间运动清理。

零方向恢复初值研究关系：
```makefile
x = 0

s0 = max(
    0,
    max_i(||r_i|| - 1),
    max_{k:gamma_k>0}(-M_k/gamma_k)
)
```

必须独立检查所有不可松弛约束。



零方向仅可作为恢复优化初值，不代表存在有效运动修正。



上述内容尚待当前真实动态矩阵验证及集中沙盒对照，不允许直接放宽最终物理验收标准。

### Sobolev 型时间域正则化

状态：



RESEARCH CANDIDATE — DEFERRED



研究对象为统一坐标度量下的跨帧修正场，而非直接抑制人体正常运动。



候选泛函：
```
R[z] = 0.5 integral(||z(t)||² + ell² ||dz/dt||²) dt
```

可进一步研究有效空间与零空间修正场的时间连续性。



跨帧比较必须处理坐标基底变化，不得直接比较未经统一映射的 SVD 坐标。



该方案暂时挂起。



本阶段不实施、不实验、不将其作为正式数学机制，不新增编号。

### 下一轮真实高压沙盒

研究区间：



第1帧实际提交结束至第2帧第一次动态联合求解。



记录完整执行阶段及真实数值变化，区分物理时间变化与求解过程中的内部候选变化。



采用三组对照：



A：当前冻结源码基线，取得完整原始数据。



B：集中验证边界精度、恢复初值、候选选择及回退处理。



C：在 B 基础上验证联合约束下的零空间最小范数清理。



保留完整残差向量、解析雅可比、SVD 数据、有效空间及零空间分量、动力学目标、速度、ROM、BOX、每条约束身份及余量、优化器候选与实际拒绝原因。



即使求解提前失败，也须保留失败之前的原始数据。



下一轮沙盒总时间不得超过15分钟。



实验通过独立审计后再决定正式源码修改。

### 保护边界

保留原始五项数学机制。



不处理 VB、耗散、内部反向补偿或脊柱专项修正。



不修改第二项 Root/Pelvis BOX。



不改变人体解剖参数、物理模型、最终物理容量及控制权边界。
```yaml
production_limits_admitted: false
```

速度标定仍仅为实验容量。

---
