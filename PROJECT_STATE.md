# PROJECT_STATE — 当前项目事实与准入状态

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

### 第三项当前进度

第三项已完成范围审计并获批划分为十个子节点。3-1 为 STATICALLY REVIEWED — OWNER ACCEPTED，接受基线 b1423e644a6f34a84c543b5e5942cca2390d260a。3-2 为 STATICALLY REVIEWED — OWNER ACCEPTED，接受基线 9493e447305770171e293dcae9b71cbcb7160c51。3-3 为 STATICALLY REVIEWED — OWNER ACCEPTED，接受基线 d7bb35fcb9b1adc3eaf6d13996f7fca5bdd4ffc4。3-4 为 STATICALLY REVIEWED — OWNER ACCEPTED，接受基线 ef03474471d9842d1104f5be36372a3dfa71e245。3-5 为 STATICALLY REVIEWED — OWNER ACCEPTED，接受基线 460f44d09eb88a6d56a7d353a2406698aa71d4df。3-6 为 STATICALLY REVIEWED — OWNER ACCEPTED，接受基线 9b2fb1494c1aa600d7a75220926f9becb047d133。3-7 为 STATICALLY REVIEWED — OWNER ACCEPTED，接受基线 54b4f245d8f1a658ed889a468edadc07b0304a53。3-8 为 STATICALLY REVIEWED — OWNER ACCEPTED，接受基线 93ce9c0251c16863c52d8f1ff8062c4c1d34e0c7。3-9 为 STATICALLY REVIEWED — OWNER ACCEPTED，接受基线 7c56bdc2c4795b0ee3c84b4e0780bb309c58658a。3-10 为 STATICALLY REVIEWED — OWNER ACCEPTED，接受基线 a31ea883a0db3de970d77b5216cd08a6291643b8。第三项十个子节点全部完成源码实施及独立静态审查，第三项整体状态为 STATICALLY REVIEWED — OWNER ACCEPTED，统一测试及运行验收尚未执行。具体问题见 [第三项权威问题登记](docs/audit/production_interface/OPEN_FINDINGS.md#第三项人体解剖约束权威问题登记)。

### 第四项当前进度

第四项主要生产调用链范围审计已完成，负责人批准以下五个子节点：

- 4-1 执行器创建权与运行上下文收敛。
- 4-2 序列初始化生命周期收敛。
- 4-3 历史动作生成器入口收敛。
- 4-4 连续动作衔接与结束生命周期。
- 4-5 动画资源生命周期收敛。

4-1 为 STATICALLY REVIEWED — OWNER ACCEPTED，接受基线 37da323d74abecd4b1adc2734285a75d55baaa38。4-2 为 STATICALLY REVIEWED — OWNER ACCEPTED，接受基线 618a0b0bdcd8552e4b1e5f888c3354302c2722cd。4-3 为 STATICALLY REVIEWED — OWNER ACCEPTED，接受基线 6bf23302f8c2ff69d631b58f60fb0c3a23bdcf33。4-4 为 STATICALLY REVIEWED — OWNER ACCEPTED，接受基线 7582f769e6a986dd917fd7d8ab289c8bc150ecd1。4-5 为 STATICALLY REVIEWED — OWNER ACCEPTED，接受基线 afe50e0bb3387717612569d8d6bacd1b5024f918。具体范围及源码位置见 [第四项权威问题登记](docs/audit/production_interface/OPEN_FINDINGS.md#第四项动作模块及执行器生命周期权威问题登记)。

### 第五项当前进度

第五项主要生产数学调用链范围审计已完成，负责人批准以下六个子节点：

- 5-1 静止骨架几何与构型底座统一。
- 5-2 有限旋转编码与解码统一。
- 5-3 有限构型映射与原生执行映射统一。
- 5-4 几何雅可比与求解变量映射统一。
- 5-5 广义速度与微分运动学统一。
- 5-6 候选、实际反馈及下游数学接口收尾。

5-1 为 STATICALLY REVIEWED — OWNER ACCEPTED，接受基线 35bbe046c4c84f96000108d5fbc683befb9f8d7b。5-2 为 STATICALLY REVIEWED — OWNER ACCEPTED，接受基线 c608cbeefd49ef89b20372ca2e8b1e94c574832b。5-3 为 STATICALLY REVIEWED — OWNER ACCEPTED，接受基线 3ca2ef9804ea8bc3a5064e66e999f063e6cad98b。5-4 为 STATICALLY REVIEWED — OWNER ACCEPTED，接受基线 07409451df07985642c1c0165b76d5bdfcbb650e。5-5 为 STATICALLY REVIEWED — OWNER ACCEPTED，接受基线 1dcd1a4f21bb08ba7d4fe83713635dc8e8f9d849。5-6 为 STATICALLY REVIEWED — OWNER ACCEPTED，接受基线 5eaf0d67611ee8a89abbbb2160d16692bf0ffaf7。具体范围及源码位置见 [第五项权威问题登记](docs/audit/production_interface/OPEN_FINDINGS.md#第五项统一骨骼变换模型及微分运动学权威问题登记)。

### 第六项当前进度

第六项主要生产调用链及既有事务依赖范围审计已完成，登记以下六个子节点：

- 6-1 完整逻辑帧资源身份与写入范围收敛。
- 6-2 逻辑帧入口及权威快照统一。
- 6-3 场景恢复顺序及既有失败分类收敛。
- 6-4 Tracker 与 Bridge 跨帧状态共同发布。
- 6-5 完整逻辑帧唯一提交基础设施。
- 6-6 动画持久化可逆写入、恢复及最终接入。

6-1 至 6-6 全部完成源码实施及独立静态审查，按负责人已批准的连续推进合同接受。第六项整体状态为 STATICALLY REVIEWED — OWNER ACCEPTED，尚未执行统一运行验收。具体范围及源码位置见 [第六项权威问题登记](docs/audit/production_interface/OPEN_FINDINGS.md#第六项完整逻辑帧状态提交边界权威问题登记)。

### Bridge拆分当前进度

整体状态：

STATICALLY REVIEWED — BRIDGE RESPONSIBILITY SPLIT COMPLETE。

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

### 第七项统一人体动力学当前进度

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

## 最新 A/B 实验证据

最新四场景 A/B 证据见 `docs/evidence/7d-4/math_comparison/comparison.json`。A 组冻结 SHA 为 `1f48ca39c2d293da9c927782e682e02fa0ed52d2`，B 组交付 SHA 为 `b523f2bc4d3136c99dc61224790f215a5fcd8d27`，B 组源码清单 SHA-256 为 `a03d66196489c4311bd8c3853362012066b502e5051da68ee94fa1f404ecdb36`。实验使用 Blender 5.1.1、24 FPS。成功提交帧为下蹲 A 1/481、B 3/481，重心转移 A 1/481、B 3/481，单腿支撑 A 0/481、B 0/481，腾空 A 1/13、B 9/13。四场景均未完成预定时长，没有共同有效非零时间区间，没有 A/B 误差改善比例或数学验收通过结论。

B 组下蹲、重心转移及腾空在 `kinematic_bridge.py:1462` 有限初始化阶段失败，均未进入后续有限构型迭代。具体拒绝条件和关节根因尚未确认。单腿支撑两组均在第 1 帧 WBC 反馈准备阶段失败。右足请求距离 0.760 m，处于 0.160–0.820 m 的允许范围内，实际距离为 0.820 m，末端跟踪误差 60 mm，允许误差 5 mm。原生 IK 的确切根因尚未确认。

冻结版本已枚举 2762 条目录树条目，其中 tests Python 文件 89 个。核心生产调用链已经静态核对。全仓库逐文件审计、全部原型入口、全部测试覆盖与数学等价性证明尚未完成。

## 历史审计方向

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

## 历史核验记录

> 状态核验日期：2026-11-30
> **Task 12 / PKG-5 已验收冻结基线**：冻结生产源码基线 `eee276b39d204ccd46f4c17f37a09ec483bfcbae`，冻结测试基线 `90f4628a0c4212f4bb0468941cdde362cd68bef2`，最终验收证据提交 `e15d342b805ef45e7d54db2edf1c2804973e81a7`（收归分支 `task/12` 合并至 `master`）；Task 7B-1 专项验收提交 `fcb35bd58eeb4e5300d5f3b28e3615be8cb7c946`、Task 7B-2 专项验收提交 `a92280bbcb2243f0b43edd10b61bbadb39c72869`（保留于 `task/7b-1` → `task/7b-2` → `task/7b-3` → `task/7b-4` 连续子分支，已合入 `master`）；Task 11 历史基线：`added88a7e27eaaa6d1644473d560c5dcf45bc80` / `07aec5d8d35e5d77ff956f160840d1c2491b770e`（收归 `task/11`）；Task 10-D 历史基线 `824c52ec73f86aa3d08245a58297118cb4a9f110` / `7f14ff722caecadec555194cc7d08f454c94c6c8`（收归 `task/10-d`）；10-C 历史收归基线 `f2501ddc7d610d554d1e813b13564ea56ce2b51a`；10-B 历史主干合并 `c45a40cbd8bfffb0447ee73bd18bccff85d6f37e`、回归基线 `2f248bf4b98776222e37bc3228506a4fb85f7c32`、证据提交 `dcf305738aa9191daeab0f002f97cf4975c12498`。 Task 7B-3 专项最终证据：`d9862ada5c392080a03efb38ea7f2e90201580d2`。 冻结执行基线 `a3720711bfdae1e759485c13f4fc3379be951534`；证据提交 `4a2f4a0743803e1cb747f0927b236dd357694c39`、`1cc2a4b18a309723dc5a0cae2a4e981e2e263f82`，证据目录 `docs/evidence/7b-4/final_acceptance/`、`docs/evidence/7b-4/final_acceptance_round2/`。
> **历史核验状态：`Task 12 / PKG-5` `COMPLETED — OWNER ACCEPTED — MERGED TO MASTER`（`d16454528e28b46e9cc60f9f6e1a10a7241eb551`）；原 16 项历史 Finding 已全部关闭（16 CLOSED / 0 OPEN）；`Task 7B-1` `COMPLETED — OWNER ACCEPTED — MERGED TO MASTER`（`BUG-01 CLOSED`）；`Task 7B-2` `COMPLETED — OWNER ACCEPTED — MERGED TO MASTER`（`BUG-01、BUG-02 CLOSED`）；`Task 7B-3`：`COMPLETED — OWNER ACCEPTED — MERGED TO MASTER`（20/20 PASS，`d9862ada`）；`Task 7B-4`：`COMPLETED — OWNER ACCEPTED — MERGED TO MASTER`。Phase 7B 已收归 `master`。`Phase 7C` 五节点划分已获负责人批准。`Task 7C-1`：`SPECIALIZED VERIFIED — OWNER ACCEPTED`，Blender 5.1.1 专项 T01–T12 全部通过（12 PASS / 0 FAIL / 0 ERROR / 0 SKIP / 0 NOT_RUN，退出码 0），冻结生产提交 `9311cfef22ac8c8651d97bcd9d00dca41dbb57fa`，证据提交 `7820fe9aec9d9831ec986ec2e3558777e48c7dc8`，证据目录 `docs/evidence/7c-1/verification/`。缓存导致的证据交付阻塞已完成完整性复核，不登记生产 BUG。`Task 7C-2`：`SPECIALIZED VERIFIED — OWNER ACCEPTED`，Blender 5.1.1 专项 T01–T16 全部通过（16 PASS / 0 FAIL / 0 ERROR / 0 SKIP / 0 NOT_RUN，退出码 0），`BUG-01 CLOSED`。冻结生产提交 `51ea7a61a9e0fe86569649b2bef0da5592e8eefb`，证据提交 `b8564d64f47567084b714ec955cb5e203953b224`，证据目录 `docs/evidence/7c-2/verification/`。有效接触至单边受力约束转换已通过专项验收；有效 GRASP 仍明确拒绝，不宣称已实现双边抓握动力学。`Task 7C-3`：`SPECIALIZED VERIFIED — OWNER ACCEPTED`，Blender 5.1.1 专项 T01–T20 全部通过（20 PASS / 0 FAIL / 0 ERROR / 0 SKIP / 0 NOT_RUN，退出码 0），冻结生产提交 `51aa68f5ad53d09efa202e207509cffe141b7831`，证据提交 `36c816f215d9d2a7f5aa9a8068ea9eb2034d3101`，证据目录 `docs/evidence/7c-3/verification/`。完整 SE(3) 候选运动目标及数学准入合同已通过专项验收。7C-1 至7C-3累计专项48/48 PASS。`Task 7C-4`：`COMPLETED — OWNER ACCEPTED`，冻结生产提交 `0082b3d775cb14b61d724432a71c98f3c02a2f16`，专项 T01–T30 全部通过（30/30 PASS），FIX-1 BUG-01、BUG-02、BUG-03 CLOSED。完整Root四元数姿态、ROOT_LOCAL三维映射、真实接触几何、白盒无摩擦单边接触、唯一生产链动力学接入及实际人体反馈均已通过验收。`Task 7C-5`：`COMPLETED — OWNER ACCEPTED`。Blender 5.1.1（Build Hash `b70da489d7f4`）全部 G01–G23 最终通过：7C联合专项78/78，7B联合专项46/46，独立历史合同47/47，FootLock 38/38，WBC 20/20，Bridge 19/19，遥测所有权17/17，连续动作3/3，独立进程重开2/2；四级统一回归 quick 19/19、physics 27/27、motion 12/12、full 42/42。专项及独立历史合同合计270项，四级回归100套次，分别统计；最终全部必要测试通过，FAIL/ERROR/SKIP/NOT_RUN均为0。第一轮T05测试初始条件BUG-01 CLOSED；第二轮G19启动封装错误已纠正，不登记生产BUG。三轮原始证据完整保留，目录 `docs/evidence/7c-5/final_acceptance/`、`docs/evidence/7c-5/final_acceptance_round2/`、`docs/evidence/7c-5/final_acceptance_round3/`；证据提交 `46f12fd30f10132b03648c7c91d38b99f6bfe982`、`4e18b0adb27f201886e8c55d40e09af8f03a383d`、`6d60bd58089598771a53fb59068ce5c0e3c6d12e`。原始404份output资产及训练场SHA-256保持不变。Phase 7C五节点全部完成并获负责人批准收归master，实际收归状态以Git引用核验为准。Phase 7D多关节动态协调已完成阶段级独立架构审计，五节点划分获项目负责人批准。7D-1负责广义姿态与真实关节空间数据合同；7D-2负责关节至分段运动及全身CoM微分映射；7D-3负责关节动量映射与整体/内部运动分解；7D-4负责约束下多关节协调及唯一生产链接入；7D-5负责真实连续动态协调及独立Blender场景验收。优先复用现有骨架、质量模型、运动学、惯性、ROM、IK/FK、Bridge、WBC及动力学求解器，仅对经独立审计确认的必要能力缺口进行最小补充。7D-1至7D-4逐节点实施并接受静态审查，不逐节点执行专项测试；全部专项脚本及7D-5验收脚本准备完成并经静态审查后，集中执行7D-1至7D-4专项、独立外部测试、对抗测试及四级统一回归。7D-5真实场景验证单独启动Blender执行，不纳入四级统一回归，不重复计数。Task 7D-1已完成实施及独立静态审查，冻结提交71e5e9ad29b6e6e08be42478bc9682214dc34a64，BUG-01代码修复完成，18项专项测试待最终集中执行。Task 7D-2已完成实施及独立静态审查，冻结提交4260a7cfdd405c7a13c76a9377dc25ea92124b31，BUG-01代码修复完成，12项专项测试待最终集中执行。Task 7D-3已完成实施及独立静态审查，冻结提交f2a6d86e4bc1be2c5ae578f288ab0cd1c08b2464，12项专项测试待最终集中执行。历史状态记录：7D-4 当时处于收尾阶段，控制权依赖审计中。7D-5 为 `FROZEN`，尚未正式进入。数学对照实验当时暂停，此前有限人体迭代修正 TASK 已撤销，当时未授权任何 BUG 代码修复。AUTOMATED_PASS不等于人工视觉验收；不得宣称完整多关节动力学、双边抓握动力学、摩擦动力学或连续跑酷已经实现。**

历史状态核对基线为 `task/7d-5` 的 `a8f4d837ac85d4f573354e5446159aa6118a76e2`。历史分支名称及证据目录不代表节点准入。

## 1. 阶段状态
| 节点 | 当前状态 | 准入 |
|---|---|---|
| PKG-5 / 09-A、09-B（含09-B-4） | 历史已验收 | 保持已完成，不重新打开 |
| Task 10-A / 10-B / 10-C / 10-D | `COMPLETED — OWNER ACCEPTED — MERGED TO MASTER` | Task 10 整体 `COMPLETED`，10-B 六层拆分、10-C、10-D 均收归 `master`，不再重新打开 |
| Task 11-A / 11-B (`FIND-R3-03` / `FIND-R3-04`) | `COMPLETED — OWNER ACCEPTED — MERGED TO MASTER` | FootLock 元数据生命周期与纯查询/支撑维持分离完成并合入 `master` |
| **Task 12-A / 12-B / 12-C / 12-D** | **`COMPLETED`** | 12-A WBC 单帧与 ROM 后反馈收敛、12-B Bridge 提交门禁与 `effective_dt` 校验、12-C 所有权收敛、12-D 联合专项与四级最终回归全通过（`BUG-01 CLOSED`） |
| **Task 12 / PKG-5（整体）** | **`COMPLETED — OWNER ACCEPTED — MERGED TO MASTER`** | 已通过独立验收并由负责人批准合入 `master` |
| **Task 7B-1** | **`COMPLETED — OWNER ACCEPTED — MERGED TO MASTER`** | Blender 5.1.1 专项 `T01–T12` `12/12 PASS`（`FAILED/SKIPPED/NOT_RUN=0`, `rc=0`）；`BUG-01 CLOSED`；生产源码零修改，证据提交 `fcb35bd58eeb4e5300d5f3b28e3615be8cb7c946`（`docs/evidence/7b-1/verification/`）；**已合入 `master`** |
| **Task 7B-2** | **`COMPLETED — OWNER ACCEPTED — MERGED TO MASTER`** | Blender 5.1.1 专项 `T01–T14` 全部通过（`14 PASS / 0 FAIL / 0 SKIP / 0 NOT_RUN`，退出码 `0`）；`BUG-01`、`BUG-02` `CLOSED`；`src/motion/contact_model.py::compute_hand_target_from_surface()`（Blob `267c6c997e0c02cd5f76b2936fc2c975ae50cf07`）与 `tests/verify_task7b2_hand_target_geometry.py`（Blob `b8381a354fc4e7e05e4b3c7013256baafa038aa4`）；证据提交 `a92280bbcb2243f0b43edd10b61bbadb39c72869`（`docs/evidence/7b-2/verification/`）；**已合入 `master`** |
| **Task 7B-3** | **`COMPLETED — OWNER ACCEPTED — MERGED TO MASTER`** | Blender 5.1.1 专项 T01–T20 两轮累计 20/20 PASS；第一轮 T01–T15 PASS、T16 FAIL、T17–T20 NOT_RUN，退出码 1；BUG-03 修复后第二轮 T16–T20 全部 PASS，退出码 0；BUG-01、BUG-02、BUG-03 CLOSED；生产源码零修改。第一轮证据提交 `238383869203aaa39218d2695c2592bd80d44a2e`，`docs/evidence/7b-3/verification/`；第二轮证据提交 `d9862ada5c392080a03efb38ea7f2e90201580d2`，`docs/evidence/7b-3/verification_round2/`。 |
| **Task 7B-4** | **`COMPLETED — OWNER ACCEPTED — MERGED TO MASTER`** | Blender 5.1.1 联合专项 46/46 PASS（7B-1 12/12、7B-2 14/14、7B-3 20/20），独立相关回归 47/47 PASS；四级回归 quick 19/19、physics 27/27、motion 12/12、full 42/42，最终各组 rc=0、FAILED=SKIPPED=NOT_RUN=0。第一轮 physics 因隔离资产遗漏停止，补齐后通过，原始失败证据保留。源训练场 SHA-256 不变；AUTOMATED_PASS 不等于人工视觉验收。冻结执行基线 `a3720711bfdae1e759485c13f4fc3379be951534`；证据提交 `4a2f4a0743803e1cb747f0927b236dd357694c39`、`1cc2a4b18a309723dc5a0cae2a4e981e2e263f82`，证据目录 `docs/evidence/7b-4/final_acceptance/`、`docs/evidence/7b-4/final_acceptance_round2/`。 |
| Phase 7C | `COMPLETED — OWNER ACCEPTED` | 7C-1：实际人体状态至动力学状态转换；7C-2：有效接触至受力约束转换；7C-3：动力学结果至运动目标转换；7C-4：唯一生产链与统一帧提交合流；7C-5：连续反馈闭环验证及联合回归。`Phase 7C` 五节点划分已获负责人批准。`Task 7C-1`：`SPECIALIZED VERIFIED — OWNER ACCEPTED`，Blender 5.1.1 专项 T01–T12 全部通过（12 PASS / 0 FAIL / 0 ERROR / 0 SKIP / 0 NOT_RUN，退出码 0），冻结生产提交 `9311cfef22ac8c8651d97bcd9d00dca41dbb57fa`，证据提交 `7820fe9aec9d9831ec986ec2e3558777e48c7dc8`，证据目录 `docs/evidence/7c-1/verification/`。缓存导致的证据交付阻塞已完成完整性复核，不登记生产 BUG。`Task 7C-2`：`SPECIALIZED VERIFIED — OWNER ACCEPTED`，Blender 5.1.1 专项 T01–T16 全部通过（16 PASS / 0 FAIL / 0 ERROR / 0 SKIP / 0 NOT_RUN，退出码 0），`BUG-01 CLOSED`。冻结生产提交 `51ea7a61a9e0fe86569649b2bef0da5592e8eefb`，证据提交 `b8564d64f47567084b714ec955cb5e203953b224`，证据目录 `docs/evidence/7c-2/verification/`。有效接触至单边受力约束转换已通过专项验收；有效 GRASP 仍明确拒绝，不宣称已实现双边抓握动力学。`Task 7C-3`：`SPECIALIZED VERIFIED — OWNER ACCEPTED`，Blender 5.1.1 专项 T01–T20 全部通过（20 PASS / 0 FAIL / 0 ERROR / 0 SKIP / 0 NOT_RUN，退出码 0），冻结生产提交 `51aa68f5ad53d09efa202e207509cffe141b7831`，证据提交 `36c816f215d9d2a7f5aa9a8068ea9eb2034d3101`，证据目录 `docs/evidence/7c-3/verification/`。完整 SE(3) 候选运动目标及数学准入合同已通过专项验收。7C-1 至7C-3累计专项48/48 PASS。`Task 7C-4`：`COMPLETED — OWNER ACCEPTED`，冻结生产提交 `0082b3d775cb14b61d724432a71c98f3c02a2f16`，专项 T01–T30 全部通过（30/30 PASS），FIX-1 BUG-01、BUG-02、BUG-03 CLOSED。完整Root四元数姿态、ROOT_LOCAL三维映射、真实接触几何、白盒无摩擦单边接触、唯一生产链动力学接入及实际人体反馈均已通过验收。`Task 7C-5`：`COMPLETED — OWNER ACCEPTED`。Blender 5.1.1（Build Hash `b70da489d7f4`）全部 G01–G23 最终通过：7C联合专项78/78，7B联合专项46/46，独立历史合同47/47，FootLock 38/38，WBC 20/20，Bridge 19/19，遥测所有权17/17，连续动作3/3，独立进程重开2/2；四级统一回归 quick 19/19、physics 27/27、motion 12/12、full 42/42。专项及独立历史合同合计270项，四级回归100套次，分别统计；最终全部必要测试通过，FAIL/ERROR/SKIP/NOT_RUN均为0。第一轮T05测试初始条件BUG-01 CLOSED；第二轮G19启动封装错误已纠正，不登记生产BUG。三轮原始证据完整保留，目录 `docs/evidence/7c-5/final_acceptance/`、`docs/evidence/7c-5/final_acceptance_round2/`、`docs/evidence/7c-5/final_acceptance_round3/`；证据提交 `46f12fd30f10132b03648c7c91d38b99f6bfe982`、`4e18b0adb27f201886e8c55d40e09af8f03a383d`、`6d60bd58089598771a53fb59068ce5c0e3c6d12e`。原始404份output资产及训练场SHA-256保持不变。Phase 7C五节点全部完成并获负责人批准收归master，实际收归状态以Git引用核验为准。Phase 7D多关节动态协调已完成阶段级独立架构审计，五节点划分获项目负责人批准。7D-1负责广义姿态与真实关节空间数据合同；7D-2负责关节至分段运动及全身CoM微分映射；7D-3负责关节动量映射与整体/内部运动分解；7D-4负责约束下多关节协调及唯一生产链接入；7D-5负责真实连续动态协调及独立Blender场景验收。优先复用现有骨架、质量模型、运动学、惯性、ROM、IK/FK、Bridge、WBC及动力学求解器，仅对经独立审计确认的必要能力缺口进行最小补充。7D-1至7D-4逐节点实施并接受静态审查，不逐节点执行专项测试；全部专项脚本及7D-5验收脚本准备完成并经静态审查后，集中执行7D-1至7D-4专项、独立外部测试、对抗测试及四级统一回归。7D-5真实场景验证单独启动Blender执行，不纳入四级统一回归，不重复计数。Task 7D-1已完成实施及独立静态审查，冻结提交71e5e9ad29b6e6e08be42478bc9682214dc34a64，BUG-01代码修复完成，18项专项测试待最终集中执行。Task 7D-2已完成实施及独立静态审查，冻结提交4260a7cfdd405c7a13c76a9377dc25ea92124b31，BUG-01代码修复完成，12项专项测试待最终集中执行。Task 7D-3已完成实施及独立静态审查，冻结提交f2a6d86e4bc1be2c5ae578f288ab0cd1c08b2464，12项专项测试待最终集中执行。历史状态记录：7D-4 当时处于收尾阶段，控制权依赖审计中。7D-5 为 `FROZEN`，尚未正式进入。数学对照实验当时暂停，此前有限人体迭代修正 TASK 已撤销，当时未授权任何 BUG 代码修复。AUTOMATED_PASS不等于人工视觉验收；不得宣称完整多关节动力学、双边抓握动力学、摩擦动力学或连续跑酷已经实现。 |

### Task 10-C 子节点职责摘要
- `10-c-child1`：接口及合同审计，已完成。
- `10-c-child2`：PlannedHandTarget 两项字段，已实现并复验。
- `10-c-child3`：左右手无损转换及 FK/IK 仲裁，已实现并复验。
- `10-c-child4`：专项及历史兼容复验、ROM 截断后 Bridge 反馈同步，已通过。

### Task 10-D 子节点职责摘要
- `10-d-1` / `10-d-2` / `10-d-3`：独立上肢时间参数化、五次平滑与无状态 FK/IK 分段目标求值，已验收并由 `10-d-5` 收敛至 `src/motion/upper_limb_trajectory.py`。
- `10-d-4`：独立上肢轨迹接入生产链、Phase 6 约束权重 `CONSTANT` 关键帧持久化及控制器重复执行清理，已验收。
- `10-d-5`：中央全身控制调度收敛，通过 `MotionPlanner -> MotionRuntimeContext.compose_planned_pose() -> KinematicPlannedPose` 统一下发至五种生产 `MotionAction`，并完成 T01–T17（17/17 PASS）及两份场景人工视觉验收（2026-11-27）。

## 2. 源码确认事实
- `src/rig/arm_ik.py` 与 `src/scene_transaction_integrity/`：前者保留五个公开领域接口及领域配置常量；后者按六层物理架构承载事务协调、注册表与身份控制、受权资源/关系操作、上肢 IK 业务操作、快照/指纹/回滚核验及提交后清理（共 81 个 Python 文件，含包初始化文件），由 `wiring._create_arm_rig_transaction_context()` 装配 15 项显式依赖。
- `src/motion/whole_body_controller.py`（Blob `230a86acaa92b580c5c0aad0e0cdacd7df224a7a`）：Task 12-A 完成 ROM 截断后最终四肢/CoM 测量重算、`ROM_CONFLICT` 使用真实请求目标误差及失败状态原子恢复；**ROM 后最终反馈所有权已正式收归 WBC 独占**。
- `src/motion/kinematic_bridge.py`（Blob `4f9cc856b9c9b34c59dd4c6a4f0cee1e1d86ef96`）：PlannedHandTarget 保留 `pole_hint_world_xyz=None` 与 `clamp_reach=True`，`convert_planned_pose_to_wbc_targets()` 无损传递并仲裁 FK/IK；Task 12-B 确立 `effective_dt` 准入门禁与 WBC/ContactModel 失败禁止提交跨帧 7 项状态（`_last_time_sec`、`_last_frame`、`last_multi_contact`、`last_active_limb_targets`、`kinematics_tracker`）；Task 12-C 清除废弃的 `_reconcile_post_rom_feedback()`（ROM 后最终反馈不再在 Bridge 重复拼接），`tracking_errors`/`rom_violations`/`unmet_constraints` 统一读取 WBC 最终结果；Phase 6 写入控制器与约束 `influence`（`CONSTANT` 插值），底层关键帧故障时可能残留部分 F-Curve（七项 Bridge 提交状态保持干净）。
- `src/motion/body_kinematics.py`（Blob `e204793ca3a326a798f75a66e24e98a945e53be7`）与 `src/motion/body_inertia.py`（Blob `0cd7efadf265072fd1665615815792f41b792f1b`）：Task 12-C 统一有效支撑接触过滤与时空快照一致性。
- `src/motion/contact_model.py`（Blob `267c6c997e0c02cd5f76b2936fc2c975ae50cf07`）：在既有 `ContactRecord`、`MultiContactState` 与 `DEFAULT_LIMB_LOCAL_ANCHORS` 基础上，Task 7B-2 新增并验收单一无状态纯几何转换函数 `compute_hand_target_from_surface()`（严格校验 `mesh:<object_name>:<polygon_index>` 与 float64 归一化切平面投影，不访问 `bpy`、不建立接触、不执行 IK/ROM）。
- `src/motion/upper_limb_trajectory.py`：公共无状态上肢轨迹模块，定义 `UpperLimbSegment`、`_evaluate_upper_limb_progress()`、`_validate_upper_limb_vector()`、`_evaluate_upper_limb_segment()`、`validate_upper_limb_segment_sequence()`；`src/motion/terrain_walk.py` 保留兼容重导出。
- `src/motion/framework.py`、`terrain_walk.py`、`run_cycle.py`、`sprint_start.py`、`sprint_brake.py`：五种生产 `MotionAction`（`StartStopWalkAction`、`TerrainWalkAction`、`RunAction`、`SprintStartAction`、`SprintBrakeAction`）均通过 `MotionRuntimeContext.compose_planned_pose()` 消费中央 `upper_limb_L/R` 轨迹并沿唯一 `Bridge -> WBC -> Rig -> MotionState` 链执行；无独立上肢输入时历史动作零退化。`MotionPlanner.execute()` 在执行前验证所有权后清空 `HandIK`/`ElbowPole` 历史动画曲线。
- `src/rig/ik.py`（Blob `f1492c748f8f143041bc6ed4b29d9529824d527f`）：定义共享 7 键常量 `FOOT_LOCK_METADATA_KEYS`；`setup_leg_ik()` 与 `reset_leg_ik()` 清理 7 项元数据；`_snapshot_leg_rig_state()` 与 `_rollback_leg_rig_state()` 脱离 Blender `IDPropertyArray` 完整捕获、恢复及核验 `FootIK.L/R` 的 7 项元数据存在性与值（不伪造缺失键，保留无关自定义属性）；`get_leg_ik_state(..., *, update_scene: bool = True)` 区分默认场景刷新与无刷新读取路径。
- `src/rig/foot_contact.py`（Blob `0b74e83a835362e9ff400106847a6f6c83dd18fc`）：`lock_foot_contact()` 先全量写入 7 项 `FOOT_LOCK_METADATA_KEYS` 再最后发布 `is_locked=True`；`unlock_foot_contact()` 在 Phase B 事务内清理 7 项元数据并显式执行 `_apply_ik_prebend_hint()` 与 `view_layer.update()` 后返回 `get_foot_support_state()`；`get_foot_support_state()` 收敛为零副作用纯查询（缺失 `FootIK`/`KneePole` 直接拒绝、不创建资源；锁定态严格校验全部 7 项格式与有限性；解锁态不消费亦不清理残留字段）；`evaluate_foot_support()` 保留主动支撑维持，先只读核验已有锁定控制器与 7 项快照完整性再进入维护写入并委托 `get_foot_support_state()`。
- `src/scene/playground_character_assembly.py`（Blob `5bb437d92cbd0d2816fffcae52ae026b35ceb0a4`）：Stage D 在 `bridge.execute_frame()` 后调用纯查询 `get_foot_support_state(arm_obj, "L")`，不再重复执行主动支撑维护。
- 19 骨骼生产运动学管线与既有 6-DOF 质心动力学管线已通过 Phase 7C 合流，完成实际人体状态、有效接触约束、动力学推进、WBC执行及实际反馈的连续闭环验收；不等同于完整多关节动力学。

## 3. 测试事实（保留统计单位和时间边界）

上一轮历史数学对照实验证据提交为 `a8f4d837ac85d4f573354e5446159aa6118a76e2`。A 组完成 29/1440 个区间，第 31 帧 ROM 失败。B 组完成 25/1440 个区间，第 27 帧角动量跟踪失败。共同 25 个区间内，角动量误差模长 RMS 为 A 组 0.591681 kg·m²/s、B 组 0.091596 kg·m²/s。两组均未完成 60 秒实验，该历史轮次未取得数学验收通过结论。
| 项目 | 有效结果 | 证据性质 |
|---|---|---|
| Input Validation | **30/30 PASS** | 拆分后基线 `2f248bf4b98776222e37bc3228506a4fb85f7c32` 实测，包含于 FULL（不另行重复计数） |
| Atomicity TEST-31～253 | **223/223 PASS** | 拆分后同一冻结源码基线 `2f248bf` 单轮完整执行；Collection TEST-225～233 包含于 Atomicity，不重复计数 |
| BUG11 | **8/8 PASS** | 拆分后基线 `2f248bf` Type A DataBlock 授权与故障窗口专项实测 |
| BUG12 | **4/4 PASS** | 拆分后基线 `2f248bf` 跨 Armature 隔离专项实测；不外推至所有自然端到端路径 |
| FULL | **42/42 自动化通过** | 33 PASSED + 9 AUTOMATED_PASS；九项人工视觉验收仍为独立待办 |
| 10-D 最终回归 `quick` / `physics` / `motion` / `full` | **19/19、27/27、12/12、42/42 PASS** (`rc=0`) | `824c52ec` 当前生产实测（`full` 含 33 PASSED + 9 AUTOMATED_PASS；九项历史人工视觉待办独立保留）；证据：`docs/evidence/10-d/final_acceptance/` |
| 迁移/受影响专项当前实现复验 | **10-C 38/38 + 10-d-2 12/12 + 10-d-3 18/18(T15 68/68) + 10-d-4 清理 PASS** | `824c52ec` 当前生产代码实测（另含 `physics_bridge_contract` 14/14），`docs/evidence/10-d/final_acceptance/migrated_checks/` |
| 10-d-5 中央全身控制专项（T01–T17） | **17/17 PASS** (`rc=0`) | Blender 5.1.1 实测 + 历史基线 `9f5f8250` 对照，`docs/evidence/10-d/10-d-5/centralized_verification/` |
| 10-D 人工视觉验收（2026-11-27） | **2/2 OWNER APPROVED** | 仅登记 `output/task10d_centralized_whole_body.blend`（1026f）与 `output/task10d_running_whole_body.blend`（528f） |
| Task 11 联合专项与连续生产链（`added88a7e`） | **A01–A19 `19/19`、B01–B20 `20/20`（B08 37 子项全过）、联合专项 `38/38`、A16 两场景重开 `PASS`** | Blender 5.1.1 实测；五种生产动作 542 帧（含 `StartStopWalkAction` 中央双侧独立上肢轨迹）、支撑状态转换 44 次、锁脚控制器最大漂移 `0`；证据：`docs/evidence/11/unified_verification/` |
| Task 11 历史专项与 WBC 复验（`added88a7e`） | **WBC `CONTRACT10-01..06` `6/6`、`09-B-4` `27/27`、地面高度 `20/20`、初始化/重置 `6/6`、`legacy_foot_contact` `PASS`** | `tests/test_task10b_wbc_failure_contract.py`、`regression_physics/`、`legacy_foot_contact/`（原 `.blend` SHA-256 不变）；`GROUP E` 历史旧记录继续保留追溯 |
| **Task 11 最终四级 `--fail-fast` 回归（`added88a7e`）** | **`quick` `19/19` (16 PASSED + 3 AUTOMATED_PASS)、`physics` `27/27` (24 PASSED + 3 AUTOMATED_PASS)、`motion` `12/12` (6 PASSED + 6 AUTOMATED_PASS)、`full` `42/42` (33 PASSED + 9 AUTOMATED_PASS)** | 全部 `rc=0`、0 FAIL/SKIPPED/NOT_RUN；`AUTOMATED_PASS` 不登记为人工视觉验收；证据：`docs/evidence/11/unified_verification/regression_*/test_report.json` |

| Task 12 联合专项（`eee276b39d` / `90f4628a0c`） | **WBC A01–A20 `20/20`、Bridge B01–B19 `19/19`、C01–C16+10-C Retirement `17/17`、连续生产链 `PASS`、B20 重开 `2/2 PASS`** | Blender 5.1.1 实测（`docs/evidence/12/final_acceptance/phase1_task12/`）；B19 保留部分 F-Curve 残余风险记录；视觉验收登记为 `OWNER WAIVED` |
| Task 12 历史合同复验 | **WBC `6/6`、10-D T01–T15 `15/15`、Task 11 FootLock `38/38`、09-B `27/27`、地面高度 `20/20`、初始化/重置 `6/6`、历史 Bridge `14/14`** | `docs/evidence/12/final_acceptance/phase2_historical/` 与 `regression_physics/`；10-D 复验 JSON 的 `head` 引用旧固定常量但实际 Worker 运行于当前仓库（原始报告未篡改） |
| **Task 12 最终四级 `--fail-fast` 回归** | **`quick` `19/19` (16P+3AP)、`physics` `27/27` (24P+3AP)、`motion` `12/12` (6P+6AP)、`full` `42/42` (33P+9AP)** | 全部 `rc=0`，`FAILED=SKIPPED=NOT_RUN=0`；`docs/evidence/12/final_acceptance/phase3_regression/`；BUG-01 过程证据保全于 `docs/evidence/12/unified_verification/`（`c9c9a2d`） |

| **Task 7B-1 专项验证（`fcb35bd5`）** | **T01–T12 `12/12 PASS`** (`rc=0`) | Blender 5.1.1 实测（`FAILED=SKIPPED=NOT_RUN=0`），生产源码零修改，证据：`docs/evidence/7b-1/verification/`；本节点专项后由 `7B-4` 完成统一回归并收归 `master` |
| **Task 7B-2 专项验证（`a92280bb`）** | **T01–T14 `14/14 PASS`** (`rc=0`) | Blender 5.1.1 实测（`14 PASS / 0 FAIL / 0 SKIP / 0 NOT_RUN`，`BUG-01`、`BUG-02 CLOSED`），证据：`docs/evidence/7b-2/verification/`；`7B-4` 已完成联合验收与四级回归并收归 `master` |
| **Task 7B-3 专项验证（`d9862ada`）** | **T01–T20 两轮累计 20/20 PASS** | Blender 5.1.1 专项 T01–T20 两轮累计 20/20 PASS；第一轮 T01–T15 PASS、T16 FAIL、T17–T20 NOT_RUN，退出码 1；BUG-03 修复后第二轮 T16–T20 全部 PASS，退出码 0；BUG-01、BUG-02、BUG-03 CLOSED；生产源码零修改。第一轮证据提交 `238383869203aaa39218d2695c2592bd80d44a2e`，`docs/evidence/7b-3/verification/`；第二轮证据提交 `d9862ada5c392080a03efb38ea7f2e90201580d2`，`docs/evidence/7b-3/verification_round2/`。 |
| **Task 7B-4 联合最终验收** | **PASS** | Blender 5.1.1 联合专项 46/46 PASS（7B-1 12/12、7B-2 14/14、7B-3 20/20），独立相关回归 47/47 PASS；四级回归 quick 19/19、physics 27/27、motion 12/12、full 42/42，最终各组 rc=0、FAILED=SKIPPED=NOT_RUN=0。第一轮 physics 因隔离资产遗漏停止，补齐后通过，原始失败证据保留。源训练场 SHA-256 不变；AUTOMATED_PASS 不等于人工视觉验收。冻结执行基线 `a3720711bfdae1e759485c13f4fc3379be951534`；证据提交 `4a2f4a0743803e1cb747f0927b236dd357694c39`、`1cc2a4b18a309723dc5a0cae2a4e981e2e263f82`，证据目录 `docs/evidence/7b-4/final_acceptance/`、`docs/evidence/7b-4/final_acceptance_round2/`。 |

证据：`docs/evidence/7b-4/final_acceptance/`、`docs/evidence/7b-4/final_acceptance_round2/`、`docs/evidence/7b-3/verification/`、`docs/evidence/7b-3/verification_round2/`、`docs/evidence/7b-2/verification/`、`docs/evidence/7b-1/verification/`、`docs/evidence/12/final_acceptance/`、`docs/evidence/12/unified_verification/`、`docs/evidence/11/unified_verification/`、`docs/evidence/10-d/final_acceptance/`、`docs/evidence/10-d/10-d-5/centralized_verification/`、`docs/evidence/10b_sixlayer_split/regression/`、`docs/evidence/10-c-integration/`；保留历史证据：`docs/evidence/fix-7/remaining_regression/round2/fix7_report.md`、`docs/evidence/fix-7/remaining_regression/round2/full/test_report.json`。

## 4. 开放问题与责任边界

以下为负责人确认的目标架构，尚未完成生产实现。全身协调器是人体运动状态的唯一决策主体。环境、接触、ROM、骨骼长度、可达性、动力学预测及运动规划均作为协调输入。几何重建负责表达协调结果。WBC 负责调度、执行及实际反馈。IK/FK 负责执行协调器下发的目标。其他模块不得独立改变人体运动目标、骨骼姿态或运动增量。物理足底接触不等于固定脚踝。

六项问题及各自审计状态见 [7D-4 收尾控制权问题登记](docs/audit/production_interface/OPEN_FINDINGS.md#7d-4-收尾控制权问题登记)。
- `OPEN_FINDINGS.md` 历史统一登记 **16 项**：**16 CLOSED / 0 OPEN**（其余 14 项历史结论与 `FIND-R3-03`/`FIND-R3-04` 关闭状态均保持不变）。
- `CORE_REPAIR_LEDGER.md` 的 **21 条冻结记录**与 `ARCHITECTURE_SYNC.md` 第 10 节 **12 项架构合同 (`CONTRACT-01..12`)** 保持原定义不变。
- Task 10、Task 11、**Task 12 / PKG-5** 均已完成验收并合入 `master`；**`Task 12-D BUG-01` 已关闭（`CLOSED`）**；历史九项人工视觉待办（含 10-D 两份已验收场景）与 Task 12 `OWNER WAIVED` 分别保留。

## 5. Git / 文档边界
- **Task 12 / PKG-5** 冻结生产基线 `eee276b39d204ccd46f4c17f37a09ec483bfcbae`、冻结测试基线 `90f4628a0c4212f4bb0468941cdde362cd68bef2`、最终验收证据提交 `e15d342b805ef45e7d54db2edf1c2804973e81a7` 经由 `task/12` 收归 `master`。
- Task 11（`added88a7e` / `07aec5d8`）、Task 10-D（`824c52ec` / `7f14ff72`）、10-C（`f2501ddc`）、10-B（`c45a40c` / `2f248bf` / `dcf3057`）历史收归记录保持不变。
- **`Task 7B-1`：`COMPLETED — OWNER ACCEPTED — MERGED TO MASTER`**（专项测试基线 `776f6de3aa8fd4cad0d4bd163481e12ee09b6382`、`tests/verify_task7b1_environment_targets.py` Blob `c62fa1626c92aa9a81757156af9b8e9e5e0e1ef9`、证据提交 `fcb35bd58eeb4e5300d5f3b28e3615be8cb7c946`，已合入 `master`）。
- **`Task 7B-2`：`COMPLETED — OWNER ACCEPTED — MERGED TO MASTER`**（专项测试基线 `6a7779c574ece598b85ca7cb03b784bcb3c9f35a`、`src/motion/contact_model.py` Blob `267c6c997e0c02cd5f76b2936fc2c975ae50cf07`、`tests/verify_task7b2_hand_target_geometry.py` Blob `b8381a354fc4e7e05e4b3c7013256baafa038aa4`、证据提交 `a92280bbcb2243f0b43edd10b61bbadb39c72869`、`docs/evidence/7b-2/verification/`，`BUG-01、BUG-02 CLOSED`，已合入 `master`）。
- `Task 7B-3`：`COMPLETED — OWNER ACCEPTED — MERGED TO MASTER`。Blender 5.1.1 专项 T01–T20 两轮累计 20/20 PASS；第一轮 T01–T15 PASS、T16 FAIL、T17–T20 NOT_RUN，退出码 1；BUG-03 修复后第二轮 T16–T20 全部 PASS，退出码 0；BUG-01、BUG-02、BUG-03 CLOSED；生产源码零修改。第一轮证据提交 `238383869203aaa39218d2695c2592bd80d44a2e`，`docs/evidence/7b-3/verification/`；第二轮证据提交 `d9862ada5c392080a03efb38ea7f2e90201580d2`，`docs/evidence/7b-3/verification_round2/`。
- `Task 7B-4`：`COMPLETED — OWNER ACCEPTED — MERGED TO MASTER`。Blender 5.1.1 联合专项 46/46 PASS（7B-1 12/12、7B-2 14/14、7B-3 20/20），独立相关回归 47/47 PASS；四级回归 quick 19/19、physics 27/27、motion 12/12、full 42/42，最终各组 rc=0、FAILED=SKIPPED=NOT_RUN=0。第一轮 physics 因隔离资产遗漏停止，补齐后通过，原始失败证据保留。源训练场 SHA-256 不变；AUTOMATED_PASS 不等于人工视觉验收。冻结执行基线 `a3720711bfdae1e759485c13f4fc3379be951534`；证据提交 `4a2f4a0743803e1cb747f0927b236dd357694c39`、`1cc2a4b18a309723dc5a0cae2a4e981e2e263f82`，证据目录 `docs/evidence/7b-4/final_acceptance/`、`docs/evidence/7b-4/final_acceptance_round2/`。Phase 7B 已收归 `master`。`Phase 7C` 五节点划分已获负责人批准。`Task 7C-1`：`SPECIALIZED VERIFIED — OWNER ACCEPTED`，Blender 5.1.1 专项 T01–T12 全部通过（12 PASS / 0 FAIL / 0 ERROR / 0 SKIP / 0 NOT_RUN，退出码 0），冻结生产提交 `9311cfef22ac8c8651d97bcd9d00dca41dbb57fa`，证据提交 `7820fe9aec9d9831ec986ec2e3558777e48c7dc8`，证据目录 `docs/evidence/7c-1/verification/`。缓存导致的证据交付阻塞已完成完整性复核，不登记生产 BUG。`Task 7C-2`：`SPECIALIZED VERIFIED — OWNER ACCEPTED`，Blender 5.1.1 专项 T01–T16 全部通过（16 PASS / 0 FAIL / 0 ERROR / 0 SKIP / 0 NOT_RUN，退出码 0），`BUG-01 CLOSED`。冻结生产提交 `51ea7a61a9e0fe86569649b2bef0da5592e8eefb`，证据提交 `b8564d64f47567084b714ec955cb5e203953b224`，证据目录 `docs/evidence/7c-2/verification/`。有效接触至单边受力约束转换已通过专项验收；有效 GRASP 仍明确拒绝，不宣称已实现双边抓握动力学。`Task 7C-3`：`SPECIALIZED VERIFIED — OWNER ACCEPTED`，Blender 5.1.1 专项 T01–T20 全部通过（20 PASS / 0 FAIL / 0 ERROR / 0 SKIP / 0 NOT_RUN，退出码 0），冻结生产提交 `51aa68f5ad53d09efa202e207509cffe141b7831`，证据提交 `36c816f215d9d2a7f5aa9a8068ea9eb2034d3101`，证据目录 `docs/evidence/7c-3/verification/`。完整 SE(3) 候选运动目标及数学准入合同已通过专项验收。7C-1 至7C-3累计专项48/48 PASS。`Task 7C-4`：`COMPLETED — OWNER ACCEPTED`，冻结生产提交 `0082b3d775cb14b61d724432a71c98f3c02a2f16`，专项 T01–T30 全部通过（30/30 PASS），FIX-1 BUG-01、BUG-02、BUG-03 CLOSED。完整Root四元数姿态、ROOT_LOCAL三维映射、真实接触几何、白盒无摩擦单边接触、唯一生产链动力学接入及实际人体反馈均已通过验收。`Task 7C-5`：`COMPLETED — OWNER ACCEPTED`。Blender 5.1.1（Build Hash `b70da489d7f4`）全部 G01–G23 最终通过：7C联合专项78/78，7B联合专项46/46，独立历史合同47/47，FootLock 38/38，WBC 20/20，Bridge 19/19，遥测所有权17/17，连续动作3/3，独立进程重开2/2；四级统一回归 quick 19/19、physics 27/27、motion 12/12、full 42/42。专项及独立历史合同合计270项，四级回归100套次，分别统计；最终全部必要测试通过，FAIL/ERROR/SKIP/NOT_RUN均为0。第一轮T05测试初始条件BUG-01 CLOSED；第二轮G19启动封装错误已纠正，不登记生产BUG。三轮原始证据完整保留，目录 `docs/evidence/7c-5/final_acceptance/`、`docs/evidence/7c-5/final_acceptance_round2/`、`docs/evidence/7c-5/final_acceptance_round3/`；证据提交 `46f12fd30f10132b03648c7c91d38b99f6bfe982`、`4e18b0adb27f201886e8c55d40e09af8f03a383d`、`6d60bd58089598771a53fb59068ce5c0e3c6d12e`。原始404份output资产及训练场SHA-256保持不变。Phase 7C五节点全部完成并获负责人批准收归master，实际收归状态以Git引用核验为准。Phase 7D多关节动态协调已完成阶段级独立架构审计，五节点划分获项目负责人批准。7D-1负责广义姿态与真实关节空间数据合同；7D-2负责关节至分段运动及全身CoM微分映射；7D-3负责关节动量映射与整体/内部运动分解；7D-4负责约束下多关节协调及唯一生产链接入；7D-5负责真实连续动态协调及独立Blender场景验收。优先复用现有骨架、质量模型、运动学、惯性、ROM、IK/FK、Bridge、WBC及动力学求解器，仅对经独立审计确认的必要能力缺口进行最小补充。7D-1至7D-4逐节点实施并接受静态审查，不逐节点执行专项测试；全部专项脚本及7D-5验收脚本准备完成并经静态审查后，集中执行7D-1至7D-4专项、独立外部测试、对抗测试及四级统一回归。7D-5真实场景验证单独启动Blender执行，不纳入四级统一回归，不重复计数。Task 7D-1已完成实施及独立静态审查，冻结提交71e5e9ad29b6e6e08be42478bc9682214dc34a64，BUG-01代码修复完成，18项专项测试待最终集中执行。Task 7D-2已完成实施及独立静态审查，冻结提交4260a7cfdd405c7a13c76a9377dc25ea92124b31，BUG-01代码修复完成，12项专项测试待最终集中执行。Task 7D-3已完成实施及独立静态审查，冻结提交f2a6d86e4bc1be2c5ae578f288ab0cd1c08b2464，12项专项测试待最终集中执行。历史状态记录：7D-4 当时处于收尾阶段，控制权依赖审计中。7D-5 为 `FROZEN`，尚未正式进入。数学对照实验当时暂停，此前有限人体迭代修正 TASK 已撤销，当时未授权任何 BUG 代码修复。AUTOMATED_PASS不等于人工视觉验收；不得宣称完整多关节动力学、双边抓握动力学、摩擦动力学或连续跑酷已经实现。
- 当前事实优先级：真实源码与对应版本测试证据 → 本文件 / `ARCHITECTURE_SYNC.md` / `OPEN_FINDINGS.md` 相互核对 → `AI_SYNC.md`、`HANDOFF.md` 摘要。
- 历史细节由既有 `CHANGELOG.md`、冻结账本及 `docs/evidence/` 保存；本状态文件不复制旧轮次日志与历史过程。
