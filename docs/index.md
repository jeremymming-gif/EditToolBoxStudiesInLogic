---
layout: home
hero:
  name: 编辑部工具箱
  text: 从来稿到成刊
  tagline: 《逻辑学研究》编辑部自用：Word/LaTeX 初排、参考文献核实、整期装配、编辑部引用库。桌面端 Windows 与 macOS 同一套界面、同一份产物。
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
  <a class="doc-card" href="/EditToolBoxStudiesInLogic/features/single"><strong>处理一篇稿件</strong><span>从初排转换开始，初排执行受支持的自动修正；人工一校由编辑线下完成。AI 辅助初排与编译修复保留材料审阅和授权步骤。</span></a>
  <a class="doc-card" href="/EditToolBoxStudiesInLogic/features/assembly"><strong>装配一整期</strong><span>整期工作台六个页签：排序与改名、生成目录、刷新页码、合并 PDF、清理临时文件、生成推送文案，用 ⌘1–⌘6 / Ctrl+1–Ctrl+6 切换；排序稿可写到任意可写目录，「刷新页码」是唯一的正文编译动作，旧「编译全部」已并入；转换时把源稿整个文件夹归档到 original/。</span></a>
  <a class="doc-card" href="/EditToolBoxStudiesInLogic/features/bibdb"><strong>治理引用库</strong><span>查库、入藏、AI 辅助处理 Bib、字段归位与字段差异批量套用：全选库值或全选 AI 值，一次改一整列。</span></a>
  <a class="doc-card" href="/EditToolBoxStudiesInLogic/features/settings"><strong>调整设置</strong><span>设置中心十项：外观、引擎与环境、路径、日志与诊断、高级与关于、窗口与托盘、语言与地区、AI 与模型、网络代理、引用库偏好。</span></a>
</div>

工作台的「最近使用」可直接打开仍存在的上次初排 PDF 或产物目录，也可返回最近的源稿、整期目录或引用库位置；已经不存在的初排产物不会列出。

想直接找某个功能？按 `⌘K` / `Ctrl+K` 打开命令面板，支持按平台搜索，不必一层层翻菜单。

## 为什么用它

<div class="steps">
  <div class="step"><strong>稿件与产物留在你本机</strong><span>常规稿件处理在本机进行；启动时可检查更新，网络 AI 功能按其页面说明与授权流程执行。</span></div>
  <div class="step"><strong>按本刊规范可配置</strong><span>模板、样式文件、参考文献体例与投稿检查清单随附，规则可核对、可替换。</span></div>
  <div class="step"><strong>离线可跑，AI 需授权</strong><span>AI 任务材料随所选范围而异；提交前请查看披露并按对应流程确认。Chat 任务书由编辑自行转交。</span></div>
</div>

## 开始之前

- 编译 PDF 需要本机有 TeX：`xelatex` 与 `biber`（Windows 可用 MiKTeX，macOS 可用 MacTeX）。
- 把 Word 稿件转成可编译初排稿时，建议装有 LibreOffice。
- 预留约 2GB 磁盘空间给应用、引擎与临时产物。

## 下载与安装

<div class="download-row">
  <a href="https://github.com/jeremymming-gif/EditToolBoxStudiesInLogic/releases/latest">⬇️ 下载最新版（Windows / macOS）</a>
  <a href="/EditToolBoxStudiesInLogic/guide/install">安装与首次打开</a>
</div>

- **Windows**：解压 zip 即用，不需要另装 Python。主程序 `编辑部工具箱.exe` 与引擎入口
  `SLCNEngine/SLCNEngine.exe` 请保持解压后的目录结构；首次运行 SmartScreen 选「更多信息 → 仍要运行」。
- **macOS**（Apple 芯片）：解压后把 `编辑部工具箱.app` 放进「应用程序」；首次打开如被拦截，**右键 → 打开**。

## 文档与反馈

- **文档**：从[三分钟上手](/guide/quickstart)开始，按任务读[功能](/features/single)各页。
- **问题与反馈**：在 [GitHub Issues](https://github.com/jeremymming-gif/EditToolBoxStudiesInLogic/issues) 报告，附上日志里的诊断信息（文本）。
- **版本记录**：[版本记录](/reference/changelog)按版本列出人读改动。
- **获取帮助**：[常见问题](/reference/faq)与[已知限制与边界](/reference/known-limitations)先看这两页。

</div>
