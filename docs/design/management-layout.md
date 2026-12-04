# No.N1 管理界面布局

管理界面以组织与员工操作为核心。左侧导航表达稳定能力域，页头提供当前页面名称与操作，内容区承载对象列表、状态和详情。

## 视觉与交互规则

| 区域 | 约定 |
|---|---|
| 基础色 | 浅色背景 #F5F6F8、内容表面 #FFFFFF、正文 #202B3D、辅助文字 #6E788A、动作强调 #4263DD；深色沿用已有主题变量 |
| 字体 | 沿用系统无衬线与中文字体；页面标题 26px，卡片标题 17px，正文 13–14px，辅助信息 12px |
| 页头 | 标题、简短描述与范围左对齐，页面操作在右侧；空间不足时整组操作换行，保持水平排列 |
| 内容 | 内容宽度上限 1280px；边距 20–28px，卡片间距 16px，单列目录卡片保持合理阅读宽度 |
| 空状态 | 标题说明当前状态，正文指向已有操作入口；不重复放置多个主要动作 |
| 员工列表 | 名称、状态、岗位与职责摘要优先；长职责、交付要求和启用准备按需展开 |
| 导航 | 侧栏与部门树共用固定 16px SVG；展开与收起仅旋转 90 度，保留 aria-expanded 和键盘按钮行为 |
| 窄屏 | 主导航可折叠，页头操作自然换行，抽屉使用可用宽度，表格在自身容器内滚动；组织页在桌面保留左右分栏，760px 以下改为上下布局 |

页面布局样式统一由现有 workforce.css 入口加载，组件引用同一份布局规则。避免新增样式入口未加载时出现新结构与旧样式混用。

## 专业审查依据

[Anthropic frontend-design](https://github.com/anthropics/skills/blob/main/skills/frontend-design/SKILL.md)用于审查信息层级、字体、阅读宽度、间距与克制的视觉表达；[Carbon 空状态](https://www.carbondesignsystem.com/building-blocks/core/patterns/empty-states)用于无数据引导；[Carbon 侧栏](https://www.carbondesignsystem.com/building-blocks/core/components/ui-shell-left-panel/guidelines)用于两级导航与展开反馈。实际页面交互通过 web-verify 检查。

## 变更验证

针对本次变更检查页头操作、空列表与已有数据、长内容展开、菜单点击与键盘展开、箭头几何中心、窄屏、深色及中英文布局。执行受影响文件静态检查和前端构建；完整回归在验收阶段安排。
