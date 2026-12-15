"""界面设计令牌：所有页面、对话框只从这里取颜色、字号和间距。

规范速览
- 字号只有 6 档：11 辅助 / 12 正文 / 13 小标题 / 15 空态标题 / 20 对话框标题 / 26 页面标题
- 字重只有 4 档：400 常规 / 600 中等 / 700 半粗 / 800 粗
- 圆角：6 输入框 / 8 按钮 / 10 卡片
- 间距：4 / 8 / 12 / 16 / 20 / 24
- 控件高度：34 标准按钮、28 行内小按钮、40 表格表头、44 表格数据行
"""
from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtGui import QFont
from PySide6.QtWidgets import QWidget

# ---------------- 颜色 ----------------
BG = "#F5F6F8"
SURFACE = "#FFFFFF"
SURFACE_SUB = "#FBFCFE"
SURFACE_ALT = "#F6F8FB"
BORDER = "#E4E8EF"
BORDER_SOFT = "#EEF1F5"
BORDER_STRONG = "#D7DDE8"
CHECK_BORDER = "#8A94A6"

TEXT = "#1D2430"
TEXT_SUB = "#445066"
TEXT_MUTED = "#5F6B7C"
TEXT_FAINT = "#98A2B3"

WHITE = "#FFFFFF"
PRIMARY = "#F4A621"
PRIMARY_HOVER = "#FFB534"
PRIMARY_DISABLED = "#F7D9A5"
PRIMARY_SOFT = "#FFF6E6"
PRIMARY_TEXT = "#352405"
PRIMARY_DARK = "#8A5A05"
PRIMARY_DISABLED_TEXT = "#8A6A32"
PRIMARY_SOFT_BORDER = "#F0D6A5"
PRIMARY_SOFT_HOVER = "#FFF1D6"
LINK = "#9A660F"
LINK_DISABLED = "#C2C8D4"

SUCCESS = "#0E7A55"
SUCCESS_SOFT = "#E7F7F0"
WARNING = "#8A5700"
WARNING_SOFT = "#FFF3DC"
DANGER = "#A93B36"
DANGER_SOFT = "#FDEBEA"
INFO = "#2F55C4"
INFO_SOFT = "#EDF1FF"
GHOST_HOVER_BORDER = "#CBD4E2"
DISABLED_TEXT = "#B9C1CE"
DANGER_SURFACE = "#FFFDFD"
DANGER_HOVER = "#FFF7F6"
DANGER_BORDER = "#EFD3D0"
INPUT_SELECT_BG = "#FDE7BE"
CONSOLE_BG = "#111827"
CONSOLE_TEXT = "#D1D5DB"

# 命中类型对应的文字色，表格列和标签共用一套
TYPE_TEXT_COLOR = {"brand": WARNING, "card": INFO, "ad": DANGER, "organic": SUCCESS}

# 表格里的语义底色（命中行 / 异常行 / 选中行）
ROW_HIT_BG = "#F3FBF7"
ROW_ERROR_BG = "#FFF6F5"
ROW_SELECT_BG = "#FFF9EB"

# 品牌标识色板（按品牌顺序循环取用）
BRAND_PALETTE = ["#F59E0B", "#4F7DF3", "#20AF7B", "#7355C9", "#D9534F", "#0EA5E9"]

# ---------------- 字号 / 字重 ----------------
FONT_MICRO = 11
FONT_BODY = 12
FONT_SECTION = 13
FONT_EMPTY = 15
FONT_DIALOG = 20
FONT_PAGE = 26
FONT_LOGO = 18        # 仅用于 Logo 字标
FONT_LOGO_LARGE = 26  # 仅用于关于页大 Logo

WEIGHT_REGULAR = 400
WEIGHT_MEDIUM = 600
WEIGHT_SEMI = 700
WEIGHT_BOLD = 800

# ---------------- 间距 / 尺寸 ----------------
SPACE_XS = 4
SPACE_SM = 8
SPACE_MD = 12
SPACE_LG = 16
SPACE_XL = 20
SPACE_2XL = 24

RADIUS_XS = 4
RADIUS_INPUT = 6
RADIUS_BUTTON = 8
RADIUS_CARD = 10
RADIUS_LOGO = 18

PAGE_MARGINS = (24, 20, 24, 16)
PAGE_GAP = 14
CARD_MARGINS = (16, 14, 16, 12)
DIALOG_MARGINS = (20, 18, 20, 16)
DIALOG_GAP = 12

BUTTON_HEIGHT = 34
BUTTON_HEIGHT_SMALL = 28
NAV_HEIGHT = 40
TABLE_HEADER_HEIGHT = 40
TABLE_ROW_HEIGHT = 44
STAT_STRIP_HEIGHT = 64
PROGRESS_HEIGHT = 12
DOT_SIZE = 6
SCROLLBAR_WIDTH = 10
SCROLLBAR_RADIUS = 5


def plain(widget: QWidget) -> QWidget:
    """透明容器：避免子容器被 QWidget 全局底色刷成灰块。"""
    widget.setObjectName("Plain")
    return widget


_WEIGHT_ENUM = {
    WEIGHT_REGULAR: QFont.Weight.Normal,
    WEIGHT_MEDIUM: QFont.Weight.DemiBold,
    WEIGHT_SEMI: QFont.Weight.Bold,
    WEIGHT_BOLD: QFont.Weight.ExtraBold,
}


def bold_font(size_px: int = FONT_BODY, weight: int = WEIGHT_SEMI) -> QFont:
    """表格单元格用的加粗字体，默认与正文同尺寸（像素制，不再混用 pt）。"""
    font = QFont("Microsoft YaHei UI")
    font.setPixelSize(size_px)
    font.setWeight(_WEIGHT_ENUM.get(weight, QFont.Weight.Bold))
    return font


def repolish(widget: QWidget) -> None:
    """改了动态属性（state）后需要手动重刷样式。"""
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)
    widget.update()


def asset_url(name: str) -> str:
    """资源文件在源码运行与打包 exe 下都能正确解析。"""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return (base / "assets" / name).as_posix()


CHECK_ICON = asset_url("check.png")
ARROW_UP = asset_url("chevron-up.png")
ARROW_DOWN = asset_url("chevron-down.png")

TOOLTIP_BG = TEXT
TOOLTIP_TEXT = WHITE

def build_style() -> str:
    """按当前主题重新生成整张样式表（颜色全部取自模块级令牌）。"""
    return f"""
* {{ font-family: "Microsoft YaHei UI", "Microsoft YaHei", sans-serif; }}
QWidget {{ background: {BG}; color: {TEXT}; font-size: {FONT_BODY}px; }}
QLabel {{ background: transparent; }}
QMainWindow {{ background: {BG}; }}
QDialog {{ background: {BG}; }}
QWidget#Plain {{ background: transparent; }}

/* ---------- 侧边栏 ---------- */
QWidget#SideBar {{ background: {SURFACE}; border-right: 1px solid {BORDER}; }}
QLabel#BrandMark {{
    background: {PRIMARY}; color: {WHITE}; border-radius: {RADIUS_CARD}px;
    font-size: {FONT_LOGO}px; font-weight: {WEIGHT_BOLD};
}}
QLabel#AboutMark {{
    background: {PRIMARY}; color: {WHITE}; border-radius: {RADIUS_LOGO}px;
    font-size: {FONT_LOGO_LARGE}px; font-weight: {WEIGHT_BOLD};
}}
QLabel#BrandName {{ font-size: {FONT_LOGO}px; font-weight: {WEIGHT_BOLD}; color: {TEXT}; }}
QLabel#BrandSub {{ font-size: {FONT_MICRO}px; color: {TEXT_MUTED}; font-weight: {WEIGHT_SEMI}; letter-spacing: 1px; }}
QLabel#NavSection {{
    font-size: {FONT_MICRO}px; font-weight: {WEIGHT_SEMI}; color: {PRIMARY_DARK};
    letter-spacing: 1px; padding-left: 6px;
}}
QPushButton#NavButton {{
    background: transparent; border: none; border-left: 3px solid transparent;
    text-align: left; padding: 0 0 0 16px; min-height: {NAV_HEIGHT}px;
    color: {TEXT_MUTED}; font-size: {FONT_BODY}px; font-weight: {WEIGHT_MEDIUM};
}}
QPushButton#NavButton:hover {{ background: {SURFACE_SUB}; color: {TEXT_SUB}; }}
QPushButton#NavButton:checked {{
    background: {PRIMARY_SOFT}; color: {PRIMARY_DARK}; border-left: 3px solid {PRIMARY}; font-weight: {WEIGHT_SEMI};
}}
QWidget#Divider {{ background: {BORDER_SOFT}; }}

/* ---------- 页头 ---------- */
QLabel#PageTitle {{ font-size: {FONT_PAGE}px; font-weight: {WEIGHT_BOLD}; color: {TEXT}; }}
QLabel#PageSub {{ font-size: {FONT_BODY}px; color: {TEXT_MUTED}; }}
QLabel#Eyebrow {{
    font-size: {FONT_MICRO}px; color: {PRIMARY_DARK}; font-weight: {WEIGHT_SEMI};
    letter-spacing: 1px;
}}
QLabel#SectionTitle {{ font-size: {FONT_SECTION}px; font-weight: {WEIGHT_BOLD}; color: {TEXT}; }}
QLabel#DialogTitle {{ font-size: {FONT_DIALOG}px; font-weight: {WEIGHT_BOLD}; color: {TEXT}; }}
QLabel#DialogSub {{ font-size: {FONT_BODY}px; color: {TEXT_MUTED}; }}
QLabel#FieldLabel {{ font-size: {FONT_BODY}px; font-weight: {WEIGHT_SEMI}; color: {TEXT_SUB}; }}
QLabel#EmptyTitle {{ font-size: {FONT_EMPTY}px; font-weight: {WEIGHT_BOLD}; color: {TEXT}; }}

/* ---------- 文本语气 ---------- */
QLabel#Muted {{ font-size: {FONT_MICRO}px; color: {TEXT_MUTED}; }}
QLabel#Caption {{ font-size: {FONT_MICRO}px; color: {TEXT_MUTED}; }}
QLabel#Faint {{ font-size: {FONT_MICRO}px; color: {TEXT_FAINT}; }}
QLabel#Meta {{ font-size: {FONT_MICRO}px; color: {TEXT_MUTED}; }}
QLabel#MetaStrong {{ font-size: {FONT_MICRO}px; font-weight: {WEIGHT_MEDIUM}; color: {TEXT_SUB}; }}
QLabel#ValueText {{ font-size: {FONT_BODY}px; color: {TEXT}; }}
QLabel#ValueStrong {{ font-size: {FONT_BODY}px; font-weight: {WEIGHT_SEMI}; color: {TEXT}; }}

/* ---------- 搜索结果预览（模拟 SERP，标题用链接色，正文用次级文字色） ---------- */
QLabel#SerpUrl {{ font-size: {FONT_BODY}px; color: {TEXT_MUTED}; }}
QLabel#SerpTitle {{ font-size: {FONT_EMPTY}px; font-weight: {WEIGHT_SEMI}; color: {LINK}; }}
QLabel#SerpDesc {{ font-size: {FONT_BODY}px; color: {TEXT_SUB}; }}

/* ---------- 容器 ---------- */
QWidget#SummaryStrip {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: {RADIUS_CARD}px; }}
QWidget#Panel {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: {RADIUS_CARD}px; }}
QWidget#FilterBar {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: {RADIUS_CARD}px; }}
QWidget#Toolbar {{ background: {SURFACE}; border-bottom: 1px solid {BORDER_SOFT}; }}
QWidget#BatchBar {{ background: {SURFACE_SUB}; border-bottom: 1px solid {BORDER_SOFT}; }}
QWidget#Footer {{ background: {SURFACE_SUB}; border-top: 1px solid {BORDER_SOFT}; }}
QWidget#TabsBox {{ background: {SURFACE_ALT}; border-radius: {RADIUS_BUTTON}px; }}
QLabel#StatNumber {{ font-size: {FONT_DIALOG}px; font-weight: {WEIGHT_BOLD}; color: {TEXT}; }}
QLabel#StatNumberSmall {{ font-size: {FONT_EMPTY}px; font-weight: {WEIGHT_BOLD}; color: {TEXT_SUB}; }}
QLabel#StatLabel {{ font-size: {FONT_MICRO}px; color: {TEXT_MUTED}; font-weight: {WEIGHT_SEMI}; }}

/* ---------- 按钮 ---------- */
QPushButton {{ font-family: inherit; }}
QPushButton#FilterTab {{
    background: transparent; border: none; border-radius: {RADIUS_INPUT}px; padding: 0 11px;
    min-height: {BUTTON_HEIGHT_SMALL}px; color: {TEXT_MUTED}; font-size: {FONT_BODY}px; font-weight: {WEIGHT_SEMI};
}}
QPushButton#FilterTab:hover {{ color: {TEXT_SUB}; }}
QPushButton#FilterTab:checked {{
    background: {SURFACE}; color: {TEXT}; border: 1px solid {BORDER_STRONG};
}}
QPushButton#PrimaryButton {{
    background: {PRIMARY}; color: {PRIMARY_TEXT}; border: 1px solid {PRIMARY};
    border-radius: {RADIUS_BUTTON}px; padding: 0 14px; min-height: {BUTTON_HEIGHT}px;
    font-size: {FONT_BODY}px; font-weight: {WEIGHT_BOLD};
}}
QPushButton#PrimaryButton:hover {{ background: {PRIMARY_HOVER}; }}
QPushButton#PrimaryButton:disabled {{
    background: {SURFACE_ALT}; border-color: {BORDER}; color: {TEXT_FAINT}; font-weight: {WEIGHT_MEDIUM};
}}
QPushButton#GhostButton {{
    background: {SURFACE}; color: {TEXT_SUB}; border: 1px solid {BORDER_STRONG};
    border-radius: {RADIUS_BUTTON}px; padding: 0 13px; min-height: {BUTTON_HEIGHT}px;
    font-size: {FONT_BODY}px; font-weight: {WEIGHT_SEMI};
}}
QPushButton#GhostButton:hover {{ background: {SURFACE_SUB}; border-color: {GHOST_HOVER_BORDER}; }}
QPushButton#GhostButton:disabled {{
    background: {SURFACE}; color: {TEXT_FAINT}; border-color: {BORDER_SOFT};
}}
QPushButton#DangerButton {{
    background: {DANGER_SURFACE}; color: {DANGER}; border: 1px solid {DANGER_BORDER};
    border-radius: {RADIUS_BUTTON}px; padding: 0 13px; min-height: {BUTTON_HEIGHT}px;
    font-size: {FONT_BODY}px; font-weight: {WEIGHT_SEMI};
}}
QPushButton#DangerButton:hover {{ background: {DANGER_HOVER}; }}
QPushButton#DangerButton:disabled {{
    background: {SURFACE}; color: {TEXT_FAINT}; border-color: {BORDER_SOFT};
}}
QPushButton#LinkButton {{
    background: transparent; border: none; color: {LINK}; font-size: {FONT_BODY}px;
    font-weight: {WEIGHT_SEMI}; padding: 0; text-align: left;
}}
QPushButton#LinkButton:hover {{ color: {PRIMARY_DARK}; }}
QPushButton#LinkButton:disabled {{ color: {LINK_DISABLED}; }}
QPushButton#RowCheck {{
    background: {SURFACE}; border: 1px solid {CHECK_BORDER}; border-radius: 4px; padding: 0;
}}
QPushButton#RowCheck:hover {{ border-color: {PRIMARY}; background: {PRIMARY_SOFT}; }}
QPushButton#RowCheck:checked {{ background: {PRIMARY}; border-color: {PRIMARY}; }}
QPushButton#RowPrimary {{
    background: transparent; color: {LINK}; border: none;
    border-radius: {RADIUS_INPUT}px; padding: 0 8px; min-height: {BUTTON_HEIGHT_SMALL}px;
    font-size: {FONT_BODY}px; font-weight: {WEIGHT_SEMI};
}}
QPushButton#RowPrimary:hover {{ background: {PRIMARY_SOFT}; color: {PRIMARY_DARK}; }}
QPushButton#RowGhost {{
    background: {SURFACE}; color: {TEXT_MUTED}; border: 1px solid {BORDER};
    border-radius: {RADIUS_INPUT}px; padding: 0 9px; min-height: {BUTTON_HEIGHT_SMALL}px;
    font-size: {FONT_BODY}px; font-weight: {WEIGHT_MEDIUM};
}}
QPushButton#RowGhost:hover {{ background: {SURFACE_SUB}; }}
QPushButton#GroupLink {{
    background: transparent; border: none; color: {TEXT_MUTED}; font-size: {FONT_MICRO}px;
    font-weight: {WEIGHT_MEDIUM}; padding: 0 3px;
}}
QPushButton#GroupLink:hover {{ color: {PRIMARY_DARK}; }}
QPushButton#GroupLink:disabled {{ color: {TEXT_FAINT}; }}
QPushButton#RowLink {{
    background: transparent; border: none; color: {TEXT_MUTED}; font-size: {FONT_BODY}px;
    font-weight: {WEIGHT_MEDIUM}; padding: 0 8px; min-height: {BUTTON_HEIGHT_SMALL}px;
    border-radius: {RADIUS_INPUT}px;
}}
QPushButton#RowLink:hover {{ color: {PRIMARY_DARK}; background: {PRIMARY_SOFT}; }}

/* ---------- 状态与标签 ---------- */
QLabel#StatusHit, QLabel#StatusPending, QLabel#StatusMiss, QLabel#StatusError, QLabel#StatusRunning {{
    border-radius: {RADIUS_INPUT}px; padding: 2px 8px; font-size: {FONT_BODY}px; font-weight: {WEIGHT_SEMI};
}}
QLabel#StatusHit {{ background: {SUCCESS_SOFT}; color: {SUCCESS}; }}
QLabel#StatusPending {{ background: {WARNING_SOFT}; color: {WARNING}; }}
QLabel#StatusMiss {{ background: {DANGER_SOFT}; color: {DANGER}; }}
QLabel#StatusError {{ background: {DANGER_SOFT}; color: {DANGER}; }}
QLabel#StatusRunning {{ background: {INFO_SOFT}; color: {INFO}; }}
QLabel#TagBrand, QLabel#TagCard, QLabel#TagAd, QLabel#TagOrganic, QLabel#TagGray {{
    border-radius: {RADIUS_INPUT}px; padding: 2px 7px; font-size: {FONT_MICRO}px; font-weight: {WEIGHT_SEMI};
}}
QLabel#TagBrand {{ background: {WARNING_SOFT}; color: {WARNING}; }}
QLabel#TagCard {{ background: {INFO_SOFT}; color: {INFO}; }}
QLabel#TagAd {{ background: {DANGER_SOFT}; color: {DANGER}; }}
QLabel#TagOrganic {{ background: {SUCCESS_SOFT}; color: {SUCCESS}; }}
QLabel#TagGray {{ background: {SURFACE_ALT}; color: {TEXT_MUTED}; }}

/* ---------- 运行状态（按 state 属性切换颜色） ---------- */
QLabel#RunStatus {{ font-size: {FONT_BODY}px; font-weight: {WEIGHT_BOLD}; color: {WARNING}; }}
QLabel#RunStatus[state="ok"] {{ color: {SUCCESS}; }}
QLabel#RunStatus[state="error"] {{ color: {DANGER}; }}
QLabel#RunStatus[state="idle"] {{ color: {TEXT_MUTED}; }}
QLabel#ProxyStatus {{ font-size: {FONT_MICRO}px; color: {TEXT_MUTED}; }}
QLabel#ProxyStatus[state="ok"] {{ color: {SUCCESS}; }}
QLabel#ProxyStatus[state="error"] {{ color: {DANGER}; }}
QLabel#ProxyStatus[state="busy"] {{ color: {TEXT_MUTED}; }}

/* ---------- 品牌分组 ---------- */
QWidget#BrandGroupHeader {{ background: {SURFACE_ALT}; border-top: 1px solid {BORDER_SOFT}; border-bottom: 1px solid {BORDER_SOFT}; }}
QLabel#BrandGroupName {{ font-size: {FONT_SECTION}px; font-weight: {WEIGHT_BOLD}; color: {TEXT}; }}
QLabel#GroupCount {{
    background: {SURFACE}; color: {TEXT_MUTED}; border: 1px solid {BORDER};
    border-radius: {RADIUS_INPUT}px; padding: 2px 7px; font-size: {FONT_MICRO}px; font-weight: {WEIGHT_MEDIUM};
}}
QLabel#GroupUrls {{ font-size: {FONT_MICRO}px; color: {TEXT_SUB}; }}

/* ---------- 表格 ---------- */
QTableWidget {{
    background: {SURFACE}; border: none; gridline-color: transparent;
    font-size: {FONT_BODY}px; color: {TEXT};
}}
QTableWidget::item {{ border-bottom: 1px solid {BORDER_SOFT}; padding: 0 8px; }}
QTableWidget::item:selected {{ background: {ROW_SELECT_BG}; color: {TEXT}; }}
QHeaderView::section {{
    background: {SURFACE_SUB}; color: {TEXT_SUB}; border: none;
    border-bottom: 1px solid {BORDER_SOFT}; padding: 0 8px;
    min-height: {TABLE_HEADER_HEIGHT}px; font-size: {FONT_BODY}px; font-weight: {WEIGHT_SEMI};
}}
QTableCornerButton::section {{ background: {SURFACE_SUB}; border: none; }}
QScrollBar:vertical {{ background: transparent; width: {SCROLLBAR_WIDTH}px; margin: 0; }}
QScrollBar:horizontal {{ background: transparent; height: {SCROLLBAR_WIDTH}px; margin: 0; }}
QScrollBar::handle:vertical {{ background: {BORDER_STRONG}; border-radius: {SCROLLBAR_RADIUS}px; min-height: 32px; margin: 2px 0; }}
QScrollBar::handle:horizontal {{ background: {BORDER_STRONG}; border-radius: {SCROLLBAR_RADIUS}px; min-width: 32px; margin: 0 2px; }}
QScrollBar::handle:vertical:hover, QScrollBar::handle:horizontal:hover {{ background: {TEXT_FAINT}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; border: none; background: transparent; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

/* ---------- 表单控件 ---------- */
QLineEdit, QPlainTextEdit, QSpinBox, QDoubleSpinBox, QComboBox {{
    background: {SURFACE}; border: 1px solid {BORDER_STRONG}; border-radius: {RADIUS_INPUT}px;
    padding: 4px 9px; selection-background-color: {INPUT_SELECT_BG}; font-size: {FONT_BODY}px;
    color: {TEXT}; min-height: 18px;
}}
QSpinBox, QDoubleSpinBox {{ padding-right: 24px; }}
QSpinBox::up-button, QDoubleSpinBox::up-button {{
    subcontrol-origin: border; subcontrol-position: top right; width: 18px;
    background: {SURFACE_SUB}; border-left: 1px solid {BORDER_STRONG};
    border-top-right-radius: {RADIUS_INPUT}px; margin: 1px 1px 0 0;
}}
QSpinBox::down-button, QDoubleSpinBox::down-button {{
    subcontrol-origin: border; subcontrol-position: bottom right; width: 18px;
    background: {SURFACE_SUB}; border-left: 1px solid {BORDER_STRONG};
    border-bottom-right-radius: {RADIUS_INPUT}px; margin: 0 1px 1px 0;
}}
QSpinBox::up-button:hover, QDoubleSpinBox::up-button:hover,
QSpinBox::down-button:hover, QDoubleSpinBox::down-button:hover {{ background: {BORDER_SOFT}; }}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{ image: url("{ARROW_UP}"); width: 8px; height: 5px; }}
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{ image: url("{ARROW_DOWN}"); width: 8px; height: 5px; }}
QLineEdit:focus, QPlainTextEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{
    border: 1px solid {PRIMARY};
}}
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled {{
    background: {SURFACE_SUB}; color: {TEXT_MUTED};
}}
QComboBox::drop-down {{ border: none; width: 18px; }}
QCheckBox {{ font-size: {FONT_BODY}px; color: {TEXT}; spacing: 7px; background: none; }}
QCheckBox:disabled {{ color: {TEXT_FAINT}; }}
QCheckBox#EngineCheck {{
    background: {SURFACE}; border: 1px solid {BORDER_STRONG}; border-radius: {RADIUS_BUTTON}px;
    padding: 9px 12px; font-weight: {WEIGHT_SEMI}; color: {TEXT_SUB};
}}
QCheckBox#EngineCheck:hover {{ border-color: {PRIMARY}; background: {PRIMARY_SOFT}; }}
QCheckBox#EngineCheck:checked {{
    background: {PRIMARY_SOFT}; border: 1px solid {PRIMARY}; color: {PRIMARY_DARK};
    font-weight: {WEIGHT_BOLD};
}}
QCheckBox::indicator {{ width: 16px; height: 16px; }}
QCheckBox::indicator:unchecked {{ border: 1px solid {CHECK_BORDER}; background: {SURFACE}; border-radius: {RADIUS_XS}px; }}
QCheckBox::indicator:unchecked:hover {{ border-color: {PRIMARY}; }}
QCheckBox::indicator:checked {{
    border: 1px solid {PRIMARY}; background: {PRIMARY}; border-radius: {RADIUS_XS}px;
    image: url("{CHECK_ICON}"); image-position: center;
}}
QGroupBox {{
    background: {SURFACE}; border: 1px solid {BORDER}; border-radius: {RADIUS_CARD}px;
    margin-top: 11px; padding: 12px 12px 10px 12px;
    font-size: {FONT_SECTION}px; font-weight: {WEIGHT_SEMI}; color: {TEXT_SUB};
}}
QGroupBox::title {{ subcontrol-origin: margin; left: 12px; padding: 0 4px; background: {SURFACE}; }}

/* ---------- 进度 / 其他 ---------- */
QProgressBar {{
    border: none; background: {BORDER_SOFT}; border-radius: 6px;
    text-align: center; color: {TEXT_SUB}; font-size: {FONT_MICRO}px;
}}
QProgressBar::chunk {{ background: {PRIMARY}; border-radius: {RADIUS_INPUT}px; }}
QPlainTextEdit#Log {{
    background: {CONSOLE_BG}; color: {CONSOLE_TEXT}; font-family: Consolas, "Microsoft YaHei UI";
    font-size: {FONT_BODY}px; border: none; border-radius: {RADIUS_INPUT}px; padding: 10px;
}}
QToolTip {{ background: {TOOLTIP_BG}; color: {TOOLTIP_TEXT}; border: none; padding: 5px 8px; }}
QScrollArea {{ background: transparent; border: none; }}
QSplitter::handle {{ background: {BG}; width: 8px; }}
QMessageBox {{ background: {BG}; }}

/* ---------- 主题切换 ---------- */
QPushButton#ThemeTab {{
    background: transparent; border: 1px solid transparent; border-radius: {RADIUS_INPUT}px;
    padding: 0 8px; min-height: 24px; color: {TEXT_MUTED};
    font-size: {FONT_MICRO}px; font-weight: {WEIGHT_SEMI};
}}
QPushButton#ThemeTab:hover {{ color: {TEXT_SUB}; background: {SURFACE_SUB}; }}
QPushButton#ThemeTab:checked {{
    background: {PRIMARY_SOFT}; color: {PRIMARY_DARK}; border: 1px solid {PRIMARY_SOFT_BORDER};
}}
QPushButton#WeatherChip {{
    background: {SURFACE_SUB}; color: {TEXT_SUB}; border: 1px solid {BORDER};
    border-radius: {RADIUS_INPUT}px; padding: 7px 10px; text-align: left;
    font-size: {FONT_MICRO}px; font-weight: {WEIGHT_SEMI};
}}
QPushButton#WeatherChip:hover {{ background: {SURFACE_ALT}; border-color: {GHOST_HOVER_BORDER}; }}

QWidget#ThemeSwitch {{ background: {SURFACE_ALT}; border-radius: {RADIUS_INPUT}px; }}

/* ---------- 状态圆点 ---------- */
QLabel#DotPending {{ background: {WARNING}; border-radius: 3px; }}
QLabel#DotHit {{ background: {SUCCESS}; border-radius: 3px; }}
QLabel#DotMiss {{ background: {DANGER}; border-radius: 3px; }}
QLabel#DotError {{ background: {TEXT_MUTED}; border-radius: 3px; }}
"""


STYLE = build_style()

# ---------------- 明暗主题 ----------------
_TOKENS = [
    "BG", "SURFACE", "SURFACE_SUB", "SURFACE_ALT", "BORDER", "BORDER_SOFT", "BORDER_STRONG",
    "CHECK_BORDER", "TEXT", "TEXT_SUB", "TEXT_MUTED", "TEXT_FAINT", "WHITE", "PRIMARY",
    "PRIMARY_HOVER", "PRIMARY_DISABLED", "PRIMARY_SOFT", "PRIMARY_TEXT", "PRIMARY_DARK",
    "PRIMARY_DISABLED_TEXT", "PRIMARY_SOFT_BORDER", "PRIMARY_SOFT_HOVER", "LINK", "LINK_DISABLED",
    "SUCCESS", "SUCCESS_SOFT", "WARNING", "WARNING_SOFT", "DANGER", "DANGER_SOFT", "INFO", "INFO_SOFT",
    "GHOST_HOVER_BORDER", "DISABLED_TEXT", "DANGER_SURFACE", "DANGER_HOVER", "DANGER_BORDER",
    "INPUT_SELECT_BG", "CONSOLE_BG", "CONSOLE_TEXT", "TOOLTIP_BG", "TOOLTIP_TEXT",
    "ROW_HIT_BG", "ROW_ERROR_BG", "ROW_SELECT_BG", "BRAND_PALETTE",
]

_LIGHT = {name: globals()[name] for name in _TOKENS}

_DARK = {
    "BG": "#0F1216",
    "SURFACE": "#171B21",
    "SURFACE_SUB": "#1B2028",
    "SURFACE_ALT": "#202630",
    "BORDER": "#2A313B",
    "BORDER_SOFT": "#232A33",
    "BORDER_STRONG": "#3A4350",
    "CHECK_BORDER": "#6B7686",
    "TEXT": "#E9EDF3",
    "TEXT_SUB": "#C6CFDB",
    "TEXT_MUTED": "#9AA5B4",
    "TEXT_FAINT": "#6C7686",
    "WHITE": "#FFFFFF",
    "PRIMARY": "#F4A621",
    "PRIMARY_HOVER": "#FFB534",
    "PRIMARY_DISABLED": "#5A4626",
    "PRIMARY_SOFT": "#2B2314",
    "PRIMARY_TEXT": "#241A04",
    "PRIMARY_DARK": "#F2B75A",
    "PRIMARY_DISABLED_TEXT": "#7A6337",
    "PRIMARY_SOFT_BORDER": "#4A3A1C",
    "PRIMARY_SOFT_HOVER": "#342A18",
    "LINK": "#E8AE4B",
    "LINK_DISABLED": "#5B6472",
    "SUCCESS": "#46D19B",
    "SUCCESS_SOFT": "#12312A",
    "WARNING": "#E9B45E",
    "WARNING_SOFT": "#32280F",
    "DANGER": "#F08B84",
    "DANGER_SOFT": "#3A1F1E",
    "INFO": "#8FB2FF",
    "INFO_SOFT": "#1B2540",
    "GHOST_HOVER_BORDER": "#46505F",
    "DISABLED_TEXT": "#5A6573",
    "DANGER_SURFACE": "#1D1514",
    "DANGER_HOVER": "#261B1A",
    "DANGER_BORDER": "#4B2F2C",
    "INPUT_SELECT_BG": "#4A3A18",
    "CONSOLE_BG": "#0B0E13",
    "CONSOLE_TEXT": "#C9D2DD",
    "TOOLTIP_BG": "#E9EDF3",
    "TOOLTIP_TEXT": "#12151A",
    "ROW_HIT_BG": "#13251E",
    "ROW_ERROR_BG": "#291B1A",
    "ROW_SELECT_BG": "#2C2413",
    "BRAND_PALETTE": ["#F5B23C", "#7AA0FF", "#3FCE93", "#A78BEF", "#EF7C77", "#3FC0E0"],
}

_THEME_MODULES = {"ui_theme", "ui_shared", "ui_library", "ui_pages", "ui_query", "ui_dialogs",
                  "ui_audit", "ui_history", "app"}
_THEME = "light"


def current_theme() -> str:
    return _THEME


def _sync_modules() -> None:
    """主题切换后，把新令牌推给已经 import 过旧值的界面模块。"""
    g = globals()
    names = _TOKENS + ["TYPE_TEXT_COLOR"]
    for mod in list(sys.modules.values()):
        name = getattr(mod, "__name__", "") or ""
        if name.split(".")[0] not in _THEME_MODULES:
            continue
        for key in names:
            if hasattr(mod, key):
                setattr(mod, key, g[key])


def set_theme(mode: str = "light", *, sync: bool = True) -> str:
    """切换明暗主题，返回重新生成的样式表。"""
    global _THEME, STYLE
    _THEME = mode if mode in ("light", "dark") else "light"
    source = _LIGHT if _THEME == "light" else _DARK
    g = globals()
    for key, value in source.items():
        g[key] = value
    g["TYPE_TEXT_COLOR"] = {"brand": WARNING, "card": INFO, "ad": DANGER, "organic": SUCCESS}
    STYLE = build_style()
    if sync:
        _sync_modules()
    return STYLE
