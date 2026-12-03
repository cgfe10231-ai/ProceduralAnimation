# HANDOFF — 当前项目交接卡片

> 2026-12-02 当前唯一准入状态：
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
> Bridge职责边界专项已完成主要生产调用链复核，进入物理拆分阶段。第一项至第六项的既有静态审查结论保持不变。Bridge拆分不属于新的正式大节点。第七项动力学统一尚未实施，其数学及上下游范围由ChatGPT独立审计。动画表现层统一归属独立于人体一致性第一项至第七项，待第七项完成后开展全仓库专项审计。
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
> 第七项保持待审计，状态为 NOT IMPLEMENTED。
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

### 当前任务

第三项十个子节点及第四项五个子节点全部完成源码实施及独立静态审查，并获项目负责人接受。第五项主要生产数学调用链范围审计已完成，负责人批准依次实施 5-1 静止骨架几何与构型底座统一、5-2 有限旋转编码与解码统一、5-3 有限构型映射与原生执行映射统一、5-4 几何雅可比与求解变量映射统一、5-5 广义速度与微分运动学统一、5-6 候选、实际反馈及下游数学接口收尾。第五项六个节点均已完成源码实施及独立静态审查，整体静态验收通过。第六项六个节点均已完成源码实施及独立静态审查。最新源码审查通过基线为8f9067ca9eb49b481e103c10384c6dd0dcc60a7f。Bridge拆分划分为四个节点，节点1已完成源码迁移并等待独立静态审查，节点2至4尚未实施。动画业务暂时保留并标记，第七项完成后开展独立全仓库动画审计。第七项保持NOT IMPLEMENTED。具体范围以 [第六项权威问题登记](docs/audit/production_interface/OPEN_FINDINGS.md#第六项完整逻辑帧状态提交边界权威问题登记) 为准。第五项范围和源码位置以 [第五项权威问题登记](docs/audit/production_interface/OPEN_FINDINGS.md#第五项统一骨骼变换模型及微分运动学权威问题登记) 为准。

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

> 核验日期：2026-11-30；Task 12 / PKG-5 冻结生产基线：`eee276b39d204ccd46f4c17f37a09ec483bfcbae`，冻结测试基线：`90f4628a0c4212f4bb0468941cdde362cd68bef2`，最终验收证据提交：`e15d342b805ef45e7d54db2edf1c2804973e81a7`（收归合入自 `task/12`）；Task 7B-1 验收证据提交：`fcb35bd58eeb4e5300d5f3b28e3615be8cb7c946`、Task 7B-2 验收证据提交：`a92280bbcb2243f0b43edd10b61bbadb39c72869`（保留于 `task/7b-1` → `task/7b-2` → `task/7b-3` → `task/7b-4` 连续子阶段分支，已合入 `master`）；Task 11 历史合入：`added88a7e27eaaa6d1644473d560c5dcf45bc80` / `07aec5d8d35e5d77ff956f160840d1c2491b770e`；10-D 历史合入 `824c52ec73f86aa3d08245a58297118cb4a9f110` / `7f14ff722caecadec555194cc7d08f454c94c6c8`；10-C 历史合入 `f2501ddc7d610d554d1e813b13564ea56ce2b51a`；10-B 历史合入 `c45a40cbd8bfffb0447ee73bd18bccff85d6f37e`。 Task 7B-3 专项最终证据：`d9862ada5c392080a03efb38ea7f2e90201580d2`。 冻结执行基线 `a3720711bfdae1e759485c13f4fc3379be951534`；证据提交 `4a2f4a0743803e1cb747f0927b236dd357694c39`、`1cc2a4b18a309723dc5a0cae2a4e981e2e263f82`，证据目录 `docs/evidence/7b-4/final_acceptance/`、`docs/evidence/7b-4/final_acceptance_round2/`。
> 本文件是摘要，不授予任务准入；须以 `PROJECT_STATE.md`、`ARCHITECTURE_SYNC.md`、`OPEN_FINDINGS.md` 及 Git 实况核对。

## 历史交接状态
- **Task 12 / PKG-5**：`COMPLETED — OWNER ACCEPTED — MERGED TO MASTER`（`Task 12-A/B/C/D` `COMPLETED`，`Task 12-D BUG-01` `CLOSED`）。
- **Task 7B-1**：`COMPLETED — OWNER ACCEPTED — MERGED TO MASTER`（Blender 5.1.1 专项 `T01–T12` `12 PASS / 0 FAIL / 0 SKIP / 0 NOT_RUN`，退出码 `0`；`BUG-01 CLOSED`；生产源码零修改，新增生产函数及模块 `0`；证据提交 `fcb35bd58eeb4e5300d5f3b28e3615be8cb7c946`，证据目录 `docs/evidence/7b-1/verification/`；**已合入 `master`**）。
- **Task 7B-2**：`COMPLETED — OWNER ACCEPTED — MERGED TO MASTER`（Blender 5.1.1 专项 `T01–T14` 全部通过，`14 PASS / 0 FAIL / 0 SKIP / 0 NOT_RUN`，退出码 `0`；`BUG-01`、`BUG-02` `CLOSED`；证据提交 `a92280bbcb2243f0b43edd10b61bbadb39c72869`，证据目录 `docs/evidence/7b-2/verification/`；**已合入 `master`**）。
- `Task 7B-3`：`COMPLETED — OWNER ACCEPTED — MERGED TO MASTER`。Blender 5.1.1 专项 T01–T20 两轮累计 20/20 PASS；第一轮 T01–T15 PASS、T16 FAIL、T17–T20 NOT_RUN，退出码 1；BUG-03 修复后第二轮 T16–T20 全部 PASS，退出码 0；BUG-01、BUG-02、BUG-03 CLOSED；生产源码零修改。第一轮证据提交 `238383869203aaa39218d2695c2592bd80d44a2e`，`docs/evidence/7b-3/verification/`；第二轮证据提交 `d9862ada5c392080a03efb38ea7f2e90201580d2`，`docs/evidence/7b-3/verification_round2/`。
- `Task 7B-4`：`COMPLETED — OWNER ACCEPTED — MERGED TO MASTER`。Blender 5.1.1 联合专项 46/46 PASS（7B-1 12/12、7B-2 14/14、7B-3 20/20），独立相关回归 47/47 PASS；四级回归 quick 19/19、physics 27/27、motion 12/12、full 42/42，最终各组 rc=0、FAILED=SKIPPED=NOT_RUN=0。第一轮 physics 因隔离资产遗漏停止，补齐后通过，原始失败证据保留。源训练场 SHA-256 不变；AUTOMATED_PASS 不等于人工视觉验收。冻结执行基线 `a3720711bfdae1e759485c13f4fc3379be951534`；证据提交 `4a2f4a0743803e1cb747f0927b236dd357694c39`、`1cc2a4b18a309723dc5a0cae2a4e981e2e263f82`，证据目录 `docs/evidence/7b-4/final_acceptance/`、`docs/evidence/7b-4/final_acceptance_round2/`。Phase 7B 已收归 `master`。`Phase 7C` 五节点划分已获负责人批准。`Task 7C-1`：`SPECIALIZED VERIFIED — OWNER ACCEPTED`，Blender 5.1.1 专项 T01–T12 全部通过（12 PASS / 0 FAIL / 0 ERROR / 0 SKIP / 0 NOT_RUN，退出码 0），冻结生产提交 `9311cfef22ac8c8651d97bcd9d00dca41dbb57fa`，证据提交 `7820fe9aec9d9831ec986ec2e3558777e48c7dc8`，证据目录 `docs/evidence/7c-1/verification/`。缓存导致的证据交付阻塞已完成完整性复核，不登记生产 BUG。`Task 7C-2`：`SPECIALIZED VERIFIED — OWNER ACCEPTED`，Blender 5.1.1 专项 T01–T16 全部通过（16 PASS / 0 FAIL / 0 ERROR / 0 SKIP / 0 NOT_RUN，退出码 0），`BUG-01 CLOSED`。冻结生产提交 `51ea7a61a9e0fe86569649b2bef0da5592e8eefb`，证据提交 `b8564d64f47567084b714ec955cb5e203953b224`，证据目录 `docs/evidence/7c-2/verification/`。有效接触至单边受力约束转换已通过专项验收；有效 GRASP 仍明确拒绝，不宣称已实现双边抓握动力学。`Task 7C-3`：`SPECIALIZED VERIFIED — OWNER ACCEPTED`，Blender 5.1.1 专项 T01–T20 全部通过（20 PASS / 0 FAIL / 0 ERROR / 0 SKIP / 0 NOT_RUN，退出码 0），冻结生产提交 `51aa68f5ad53d09efa202e207509cffe141b7831`，证据提交 `36c816f215d9d2a7f5aa9a8068ea9eb2034d3101`，证据目录 `docs/evidence/7c-3/verification/`。完整 SE(3) 候选运动目标及数学准入合同已通过专项验收。7C-1 至7C-3累计专项48/48 PASS。`Task 7C-4`：`COMPLETED — OWNER ACCEPTED`，冻结生产提交 `0082b3d775cb14b61d724432a71c98f3c02a2f16`，专项 T01–T30 全部通过（30/30 PASS），FIX-1 BUG-01、BUG-02、BUG-03 CLOSED。完整Root四元数姿态、ROOT_LOCAL三维映射、真实接触几何、白盒无摩擦单边接触、唯一生产链动力学接入及实际人体反馈均已通过验收。`Task 7C-5`：`COMPLETED — OWNER ACCEPTED`。Blender 5.1.1（Build Hash `b70da489d7f4`）全部 G01–G23 最终通过：7C联合专项78/78，7B联合专项46/46，独立历史合同47/47，FootLock 38/38，WBC 20/20，Bridge 19/19，遥测所有权17/17，连续动作3/3，独立进程重开2/2；四级统一回归 quick 19/19、physics 27/27、motion 12/12、full 42/42。专项及独立历史合同合计270项，四级回归100套次，分别统计；最终全部必要测试通过，FAIL/ERROR/SKIP/NOT_RUN均为0。第一轮T05测试初始条件BUG-01 CLOSED；第二轮G19启动封装错误已纠正，不登记生产BUG。三轮原始证据完整保留，目录 `docs/evidence/7c-5/final_acceptance/`、`docs/evidence/7c-5/final_acceptance_round2/`、`docs/evidence/7c-5/final_acceptance_round3/`；证据提交 `46f12fd30f10132b03648c7c91d38b99f6bfe982`、`4e18b0adb27f201886e8c55d40e09af8f03a383d`、`6d60bd58089598771a53fb59068ce5c0e3c6d12e`。原始404份output资产及训练场SHA-256保持不变。Phase 7C五节点全部完成并获负责人批准收归master，实际收归状态以Git引用核验为准。Phase 7D多关节动态协调已完成阶段级独立架构审计，五节点划分获项目负责人批准。7D-1负责广义姿态与真实关节空间数据合同；7D-2负责关节至分段运动及全身CoM微分映射；7D-3负责关节动量映射与整体/内部运动分解；7D-4负责约束下多关节协调及唯一生产链接入；7D-5负责真实连续动态协调及独立Blender场景验收。优先复用现有骨架、质量模型、运动学、惯性、ROM、IK/FK、Bridge、WBC及动力学求解器，仅对经独立审计确认的必要能力缺口进行最小补充。7D-1至7D-4逐节点实施并接受静态审查，不逐节点执行专项测试；全部专项脚本及7D-5验收脚本准备完成并经静态审查后，集中执行7D-1至7D-4专项、独立外部测试、对抗测试及四级统一回归。7D-5真实场景验证单独启动Blender执行，不纳入四级统一回归，不重复计数。Task 7D-1已完成实施及独立静态审查，冻结提交71e5e9ad29b6e6e08be42478bc9682214dc34a64，BUG-01代码修复完成，18项专项测试待最终集中执行。Task 7D-2已完成实施及独立静态审查，冻结提交4260a7cfdd405c7a13c76a9377dc25ea92124b31，BUG-01代码修复完成，12项专项测试待最终集中执行。Task 7D-3已完成实施及独立静态审查，冻结提交f2a6d86e4bc1be2c5ae578f288ab0cd1c08b2464，12项专项测试待最终集中执行。历史状态记录：7D-4 当时处于收尾阶段，控制权依赖审计中。7D-5 为 `FROZEN`，尚未正式进入。数学对照实验当时暂停，此前有限人体迭代修正 TASK 已撤销，当时未授权任何 BUG 代码修复。AUTOMATED_PASS不等于人工视觉验收；不得宣称完整多关节动力学、双边抓握动力学、摩擦动力学或连续跑酷已经实现。

历史状态核对基线为 `task/7d-5` 的 `a8f4d837ac85d4f573354e5446159aa6118a76e2`。历史分支名称及证据目录不代表节点准入。

上一轮历史数学对照实验证据提交为 `a8f4d837ac85d4f573354e5446159aa6118a76e2`。A 组完成 29/1440 个区间，第 31 帧 ROM 失败。B 组完成 25/1440 个区间，第 27 帧角动量跟踪失败。共同 25 个区间内，角动量误差模长 RMS 为 A 组 0.591681 kg·m²/s、B 组 0.091596 kg·m²/s。两组均未完成 60 秒实验，该历史轮次未取得数学验收通过结论。

六项问题及各自审计状态见 [7D-4 收尾控制权问题登记](docs/audit/production_interface/OPEN_FINDINGS.md#7d-4-收尾控制权问题登记)。 目标架构与审计顺序见 [ARCHITECTURE_SYNC.md](ARCHITECTURE_SYNC.md#phase-7d多关节动态协调)。
- **原 16 项历史 Finding**：**16 CLOSED / 0 OPEN**；**21 项冻结记录**与 **12 项架构合同** 保持原定义。

| 子节点 | 实现边界与关键 Blob | 状态 |
|---|---|---|
| 12-A (WBC) | `src/motion/whole_body_controller.py` (`230a86acaa92b580c5c0aad0e0cdacd7df224a7a`)：ROM 截断后重测最终四肢/CoM 反馈、真实请求误差 `ROM_CONFLICT`、单帧状态捕获与失败原子回滚 | `COMPLETED` |
| 12-B (Bridge) | `src/motion/kinematic_bridge.py` (`4f9cc856b9c9b34c59dd4c6a4f0cee1e1d86ef96`)：`effective_dt` 准入门禁、WBC/ContactModel 失败禁止提交跨帧 7 项状态（允许诊断返回、不污染后续帧） | `COMPLETED` |
| 12-C (所有权) | 删除废弃 `_reconcile_post_rom_feedback()`（ROM 后最终反馈归 WBC 独占），`body_kinematics.py` (`e204793ca3a326a798f75a66e24e98a945e53be7`) 与 `body_inertia.py` (`0cd7efadf265072fd1665615815792f41b792f1b`) 遥测状态所有权收敛 | `COMPLETED` |
| 12-D & BUG-01 | 完成联合专项、历史合同复验与四级 `--fail-fast` 最终回归；`tests/verify_task6gc_r3b1_bridge.py` (`eb99144187291e8acd3ad2f3399fc955096c9e45`) `test_10_variable_dt_and_kinematic_scaling()` 修复直腿超限并隔离零 `dt` 测试 | `COMPLETED` (`BUG-01 CLOSED`) |

## Task 12 最终联合验收证据（`docs/evidence/12/final_acceptance/`）
| 项目 | 实测结果 | 证据路径与说明 |
|---|---|---|
| WBC A01–A20 | **20/20 PASS** (`rc=0`) | `phase1_task12/wbc_results.json` |
| Bridge B01–B19 | **19/19 PASS** (`rc=0`) | `phase1_task12/bridge_results.json`（保留 B19 部分 F-Curve 残余风险记录） |
| C01–C16 及 10-C Retirement | **17/17 PASS** (`rc=0`) | `phase1_task12/telemetry_results.json` |
| 连续生产链 | **PASS** (`rc=0`) | `phase1_task12/continuous_results.json`（5 种动作、`296f` 四种双臂 FK/IK、10 次锁足切换、`Reset` 与不等步长失败重试 `dt=0.06s`） |
| B20 场景独立重开 | **2/2 PASS** (`rc=0`) | `phase1_task12/reopen_results.json`、`phase1_task12/reopen_artifacts/`（`OWNER WAIVED`） |
| 历史合同联合复验 | WBC `6/6`、10-D T01–T15 `15/15`、Task 11 FootLock `38/38`、09-B `27/27`、地面高度 `20/20`、初始化与重置 `6/6` | `phase2_historical/`（含原始 `.log` 与 JSON） |
| `quick` / `physics` / `motion` / `full` (`--fail-fast`) | **19/19** (16P+3AP)、**27/27** (24P+3AP，含历史 Bridge **14/14 PASS**)、**12/12** (6P+6AP)、**42/42** (33P+9AP) | `phase3_regression/regression_*/test_report.json`（全部 `rc=0`，`FAILED=SKIPPED=NOT_RUN=0`） |

## 保留风险、验收边界与纪律
1. B19 底层关键帧写入故障可产生部分 F-Curve 残留，七项 Bridge 提交状态保持完整，但不宣称 Blender 关键帧写入完全事务原子化。
2. 10-D 历史复验 JSON 的 `head` 字段引用旧固定常量，实际 Worker 使用当前仓库目录；不得篡改原始报告。
3. Task 12 人工视觉验收登记为 `OWNER WAIVED`。
4. 历史九项人工视觉待办保持原登记（10-D 两份场景 `output/task10d_centralized_whole_body.blend` 与 `output/task10d_running_whole_body.blend` 保持原验收登记）。
5. 19 骨骼运动学管线与 6-DOF 质心动力学管线已完成 Phase 7C 生产合流及连续实际状态反馈验证；Bridge 的纯运动学输入进入统一全身协调生产链。Phase 7D 的当前准入以文首状态声明为准。
- 历史归档目录：Task 7B-4 `docs/evidence/7b-4/final_acceptance/`、`docs/evidence/7b-4/final_acceptance_round2/`（`1cc2a4b1`）；Task 7B-3 `docs/evidence/7b-3/verification/` 与 `docs/evidence/7b-3/verification_round2/`（`d9862ada`）；Task 7B-2 `docs/evidence/7b-2/verification/`（`a92280bb`）；Task 7B-1 `docs/evidence/7b-1/verification/`（`fcb35bd5`）；Task 12 BUG-01 过程保全 `docs/evidence/12/unified_verification/`（`c9c9a2d`）；Task 11 `docs/evidence/11/unified_verification/`；10-D `docs/evidence/10-d/`；10-C `docs/evidence/10-c-integration/`；10-B `docs/evidence/10b_sixlayer_split/regression/`。
- 本轮仅同步六份授权文档。
