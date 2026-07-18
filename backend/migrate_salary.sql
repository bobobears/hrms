-- 薪酬模块数据库迁移
-- 三表结构：salary_standards / salary_sheets / salary_details
-- 运行: sqlite3 ~/hrms/db/hrms.db < ~/hrms/backend/migrate_salary.sql

-- ═══════════════════════════════════════════════
-- 1. 薪资标准表（每人一条）
-- ═══════════════════════════════════════════════
CREATE TABLE IF NOT EXISTS salary_standards (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    employee_id     TEXT    NOT NULL UNIQUE,               -- 工号（关联 employees）
    base_salary     REAL    NOT NULL DEFAULT 0,            -- 基本工资
    social_base     REAL    NOT NULL DEFAULT 0,            -- 社保基数（用于自动计算社保/公积金）
    social_rate     REAL    NOT NULL DEFAULT 0.08,         -- 社保个人比例（默认8%）
    housing_fund_base  REAL NOT NULL DEFAULT 0,            -- 公积金基数
    housing_fund_rate  REAL NOT NULL DEFAULT 0.05,         -- 公积金个人比例（默认5%）

    -- 补助标准（固定从标准复制到每月）
    allow_admin     REAL    NOT NULL DEFAULT 0,            -- 行政补助
    allow_position  REAL    NOT NULL DEFAULT 0,            -- 岗位补助
    allow_skill     REAL    NOT NULL DEFAULT 0,            -- 技能补助
    allow_seniority REAL    NOT NULL DEFAULT 0,            -- 工龄补助
    allow_special   REAL    NOT NULL DEFAULT 0,            -- 特别补助
    allow_other     REAL    NOT NULL DEFAULT 0,            -- 其他补助（标准值，明细见备注）

    notes           TEXT,                                  -- 备注（如其他补助说明）
    updated_at      TEXT    NOT NULL DEFAULT (datetime('now', 'localtime')),

    FOREIGN KEY (employee_id) REFERENCES employees(employee_id)
);

-- ═══════════════════════════════════════════════
-- 2. 月度工资表主表
-- ═══════════════════════════════════════════════
CREATE TABLE IF NOT EXISTS salary_sheets (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    year            INTEGER NOT NULL,
    month           INTEGER NOT NULL,
    status          TEXT    NOT NULL DEFAULT 'draft',      -- draft / confirmed / paid
    total_gross     REAL    NOT NULL DEFAULT 0,            -- 应发合计
    total_deduct    REAL    NOT NULL DEFAULT 0,            -- 扣款合计
    total_net       REAL    NOT NULL DEFAULT 0,            -- 实发合计
    employee_count  INTEGER NOT NULL DEFAULT 0,           -- 人数
    created_at      TEXT    NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at      TEXT    NOT NULL DEFAULT (datetime('now', 'localtime')),
    UNIQUE(year, month)
);

-- ═══════════════════════════════════════════════
-- 3. 每月每人工资明细表
-- ═══════════════════════════════════════════════
CREATE TABLE IF NOT EXISTS salary_details (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    sheet_id        INTEGER NOT NULL,                     -- 关联工资表
    employee_id     TEXT    NOT NULL,                      -- 工号

    -- 基本工资（蓝 col-basic）
    base_salary     REAL    NOT NULL DEFAULT 0,

    -- 补助（紫 col-allow）— 合计 = 7项之和
    allow_admin     REAL    NOT NULL DEFAULT 0,
    allow_position  REAL    NOT NULL DEFAULT 0,
    allow_skill     REAL    NOT NULL DEFAULT 0,
    allow_seniority REAL    NOT NULL DEFAULT 0,
    allow_special   REAL    NOT NULL DEFAULT 0,
    allow_other     REAL    NOT NULL DEFAULT 0,
    allow_other_json TEXT,                                 -- 其他补助子项JSON：[{"note":"交通补助","amount":100}, ...]

    -- 考勤（橙 col-attend）
    attend_meal     REAL    NOT NULL DEFAULT 0,            -- 误餐津贴
    attend_field    REAL    NOT NULL DEFAULT 0,            -- 外勤津贴
    attend_overtime REAL    NOT NULL DEFAULT 0,            -- 延时津贴
    attend_extra    REAL    NOT NULL DEFAULT 0,            -- 加班工资

    -- 绩效（绿 col-perf）
    perf_public_health REAL NOT NULL DEFAULT 0,            -- 公卫计件
    perf_other      REAL    NOT NULL DEFAULT 0,            -- 其他绩效

    -- 扣发（红 col-deduct）
    deduct_attend   REAL    NOT NULL DEFAULT 0,            -- 考勤扣发
    deduct_social   REAL    NOT NULL DEFAULT 0,            -- 社保个人部分（自动计算）
    deduct_housing  REAL    NOT NULL DEFAULT 0,            -- 公积金个人部分（自动计算）
    deduct_other    REAL    NOT NULL DEFAULT 0,            -- 其他扣款合计
    deduct_other_json TEXT,                                -- 其他扣款子项JSON：[{"note":"迟到扣款","amount":50}, ...]

    -- 计算汇总（灰 col-subtotal）
    total_gross     REAL    NOT NULL DEFAULT 0,            -- 应发 = base + allowances + attend + perf
    total_deduct    REAL    NOT NULL DEFAULT 0,            -- 扣款 = deduct_attend + deduct_social + deduct_housing + deduct_other
    total_net       REAL    NOT NULL DEFAULT 0,            -- 实发 = total_gross - total_deduct

    -- 元数据
    source          TEXT    NOT NULL DEFAULT 'new',        -- 数据来源：new/from_standard/from_last_month/manual
    created_at      TEXT    NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at      TEXT    NOT NULL DEFAULT (datetime('now', 'localtime')),

    FOREIGN KEY (sheet_id) REFERENCES salary_sheets(id) ON DELETE CASCADE,
    FOREIGN KEY (employee_id) REFERENCES employees(employee_id)
);

CREATE INDEX IF NOT EXISTS idx_salary_details_sheet ON salary_details(sheet_id);
CREATE INDEX IF NOT EXISTS idx_salary_details_emp  ON salary_details(employee_id);
