---
layout: home
hero:
  name: 编辑部工具箱
  text: 从来稿到成刊
  tagline: 《逻辑学研究》编辑部自用：Word/LaTeX 初排、参考文献核实、整期装配与引用库。Windows 与 macOS 同一套界面、同一份产物。
  image:
    # ℵ 品牌图：复用 GUI 的 slate 双档资产，浅/深模式各取对应一档
    light: /logo-hero-light.png
    dark: /logo-hero-dark.png
    alt: 编辑部工具箱
  actions:
    - theme: brand
      text: 三分钟上手
      link: /guide/quickstart
    - theme: alt
      text: 下载最新版（Windows / macOS）
      link: https://github.com/jeremymming-gif/EditToolBoxStudiesInLogic/releases/latest
    - theme: alt
      text: 安装与首次打开
      link: /guide/install
---

<div class="home-section">

## 第一次来？

- [安装与首次打开](/guide/install)：解压、首次打开、系统提示怎么处理。
- [三分钟上手](/guide/quickstart)：拿到一篇来稿后的最短路径。
- [系统要求](/guide/system-requirements)：TeX、LibreOffice 与磁盘空间。
- [常见问题](/reference/faq)：联网与费用、编译失败、打不开。
- [版本记录](/reference/changelog)：每个版本的人读改动。

## 我当前要做的事

<div class="doc-cards doc-cards-2">
  <a class="doc-card" href="/EditToolBoxStudiesInLogic/features/single"><strong>处理一篇稿件</strong><span>把 Word / LaTeX 来稿转成本刊模板初排稿，按需编译 PDF；AI 辅助只出建议，人工一校由编辑线下完成。</span></a>
  <a class="doc-card" href="/EditToolBoxStudiesInLogic/features/assembly"><strong>装配一整期</strong><span>整期工作台六个页签：排序与改名、生成目录、刷新页码、合并 PDF、清理临时文件、生成推送文案，彼此独立，用 ⌘1–⌘6 / Ctrl+1–Ctrl+6 切换。</span></a>
  <a class="doc-card" href="/EditToolBoxStudiesInLogic/features/bibdb"><strong>治理引用库</strong><span>查库、入藏、AI 辅助处理 Bib、字段归位与查重合并；写库先预演、确认后只留本地提交。</span></a>
  <a class="doc-card" href="/EditToolBoxStudiesInLogic/features/settings"><strong>调整设置</strong><span>外观、引擎与环境、路径、日志与诊断、高级与关于、窗口与托盘、语言与地区、AI 与模型、网络代理、引用库偏好，共十项。</span></a>
</div>

按 `⌘K` / `Ctrl+K` 打开命令面板，搜功能或页面。

## 为什么用它

<div class="steps">
  <div class="step"><strong>稿件与产物留在你本机</strong><span>常规处理在本机完成；AI 外发要你先看材料并确认，Chat 任务书由你自行转交。</span></div>
  <div class="step"><strong>按本刊规范可配置</strong><span>模板、样式文件与参考文献体例随附，规则可核对、可替换。</span></div>
  <div class="step"><strong>离线可跑，AI 需授权</strong><span>普通初排、整期装配与离线回读可断网完成；联网功能只在启动检查更新或你确认发送时联网。</span></div>
</div>

## 开始之前

- 编译 PDF 需要本机有 TeX：`xelatex` 与 `biber`（Windows 可用 MiKTeX，macOS 可用 MacTeX）。
- 转换含公式的 Word 稿件建议装有 LibreOffice。
- 预留约 2GB 磁盘空间给应用、引擎与临时产物。

## 下载与安装

<div class="download-row">
  <a href="https://github.com/jeremymming-gif/EditToolBoxStudiesInLogic/releases/latest">下载最新版（Windows / macOS）</a>
  <a href="/EditToolBoxStudiesInLogic/guide/install">安装与首次打开</a>
</div>

- **Windows**：解压 zip 即用，不用另装 Python。保留目录结构（`编辑部工具箱.exe` 与 `SLCNEngine/SLCNEngine.exe` 在同一父目录）；首次运行 SmartScreen 选「更多信息 → 仍要运行」。
- **macOS**（Apple 芯片）：把 `编辑部工具箱.app` 放进「应用程序」；首次打开如被拦截，**右键 → 打开**。

## 文档与反馈

- **文档**：从[三分钟上手](/guide/quickstart)开始，按任务看各功能页。
- **问题与反馈**：在 [GitHub Issues](https://github.com/jeremymming-gif/EditToolBoxStudiesInLogic/issues) 报告，附上版本、复现步骤与「复制诊断信息」得到的内容。
- **版本记录**：[版本记录](/reference/changelog)按版本列出改动。
- **获取帮助**：先看[常见问题](/reference/faq)与[已知限制与边界](/reference/known-limitations)。

</div>
