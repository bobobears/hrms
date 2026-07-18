"""HRMS 后端 — 员工档案管理 + 多用户认证 + 角色权限"""

import hashlib
import json
import os
import secrets
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

import aiosqlite
import jinja2
import openpyxl
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse, StreamingResponse
from pydantic import BaseModel

# ── 路径 ──
BASE_DIR = Path(__file__).resolve().parent.parent
DB_PATH = BASE_DIR / "db" / "hrms.db"
TEMPLATE_DIR = BASE_DIR / "backend" / "templates"

SECRET_KEY = os.environ.get("HRMS_SECRET", secrets.token_hex(32))


# ── Token 与会话管理 ──

def make_token() -> str:
    return secrets.token_hex(32)


_active_tokens: dict[str, dict] = {}  # token -> {username, role, display_name}


# ── 所有员工字段（导入时用） ──

_ALL_EMPLOYEE_FIELDS = [
    "employee_id", "name", "gender", "birth_date", "id_card",
    "phone", "email", "department", "position", "hire_date",
    "employment_type", "political_status", "party_date",
    "education", "school", "major", "qualification",
    "professional_qualification", "qualification_date", "title_date",
    "practice_cert_no", "register_cert_no", "practice_scope",
    "emergency_contact", "emergency_phone",
    "status", "resign_date", "resign_reason", "remarks",
    "bank_name", "branch_name", "card_number", "cardholder", "card_effective_date",
    "admin_dept", "admin_position", "admin_level",
    "tech_dept", "tech_position",
]


# ── Pydantic 模型 ──

class EmployeeCreate(BaseModel):
    employee_id: str
    name: str
    gender: str
    birth_date: str
    id_card: Optional[str] = None
    phone: str
    email: Optional[str] = None
    department: Optional[str] = ""
    position: Optional[str] = ""
    hire_date: Optional[str] = ""
    employment_type: Optional[str] = ""
    political_status: Optional[str] = None
    party_date: Optional[str] = None
    education: Optional[str] = None
    school: Optional[str] = None
    major: Optional[str] = None
    qualification: Optional[str] = None
    professional_qualification: Optional[str] = None
    qualification_date: Optional[str] = None
    title_date: Optional[str] = None
    practice_cert_no: Optional[str] = None
    register_cert_no: Optional[str] = None
    practice_scope: Optional[str] = None
    emergency_contact: Optional[str] = None
    emergency_phone: Optional[str] = None
    status: Optional[str] = "在职"
    resign_date: Optional[str] = None
    resign_reason: Optional[str] = None
    remarks: Optional[str] = None
    bank_name: Optional[str] = None
    branch_name: Optional[str] = None
    card_number: Optional[str] = None
    cardholder: Optional[str] = None
    card_effective_date: Optional[str] = None
    admin_dept: Optional[str] = ""
    admin_position: Optional[str] = ""
    admin_level: Optional[str] = ""
    tech_dept: Optional[str] = ""
    tech_position: Optional[str] = ""

    @classmethod
    def validate_gender(cls, v):
        if v not in ("男", "女"):
            raise ValueError("性别只能为 男 或 女")
        return v

    @classmethod
    def validate_employment_type(cls, v):
        allowed = ("在编", "合同", "劳务派遣", "临聘", "退休返聘")
        if v not in allowed:
            raise ValueError(f"用工形式必须为: {', '.join(allowed)}")
        return v

    @classmethod
    def validate_status(cls, v):
        allowed = ("在职", "离职", "退休", "停薪留职")
        if v is not None and v not in allowed:
            raise ValueError(f"在职状态必须为: {', '.join(allowed)}")
        return v


class EmployeeUpdate(BaseModel):
    employee_id: Optional[str] = None
    name: Optional[str] = None
    gender: Optional[str] = None
    birth_date: Optional[str] = None
    id_card: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    department: Optional[str] = None
    position: Optional[str] = None
    hire_date: Optional[str] = None
    employment_type: Optional[str] = None
    political_status: Optional[str] = None
    party_date: Optional[str] = None
    education: Optional[str] = None
    school: Optional[str] = None
    major: Optional[str] = None
    qualification: Optional[str] = None
    professional_qualification: Optional[str] = None
    qualification_date: Optional[str] = None
    title_date: Optional[str] = None
    practice_cert_no: Optional[str] = None
    register_cert_no: Optional[str] = None
    practice_scope: Optional[str] = None
    emergency_contact: Optional[str] = None
    emergency_phone: Optional[str] = None
    status: Optional[str] = None
    resign_date: Optional[str] = None
    resign_reason: Optional[str] = None
    remarks: Optional[str] = None
    bank_name: Optional[str] = None
    branch_name: Optional[str] = None
    card_number: Optional[str] = None
    cardholder: Optional[str] = None
    card_effective_date: Optional[str] = None
    admin_dept: Optional[str] = None
    admin_position: Optional[str] = None
    admin_level: Optional[str] = None
    tech_dept: Optional[str] = None
    tech_position: Optional[str] = None


class UserCreate(BaseModel):
    username: str
    password: str
    display_name: Optional[str] = ""
    role: Optional[str] = "viewer"


class UserUpdate(BaseModel):
    password: Optional[str] = None
    display_name: Optional[str] = None
    role: Optional[str] = None
    active: Optional[int] = None


# ── 数据库工具 ──

async def get_db():
    db = await aiosqlite.connect(str(DB_PATH))
    db.row_factory = aiosqlite.Row
    yield db
    await db.close()


# ── 认证中间件 ──

async def require_login(request: Request):
    token = request.cookies.get("session")
    if not token or token not in _active_tokens:
        return None
    return _active_tokens[token]


def require_role(role: str):
    """装饰器工厂：检查当前用户是否拥有指定角色或以上权限。admin > editor > viewer"""
    ROLE_ORDER = {"admin": 3, "editor": 2, "viewer": 1}

    def decorator(func):
        async def wrapper(request: Request, *args, **kwargs):
            user = await require_login(request)
            if user is None:
                raise HTTPException(401, "未登录")
            if ROLE_ORDER.get(user["role"], 0) < ROLE_ORDER.get(role, 1):
                raise HTTPException(403, "权限不足")
            return await func(request, *args, **kwargs)
        return wrapper
    return decorator


# ── 应用 ──

@asynccontextmanager
async def lifespan(app: FastAPI):
    if not DB_PATH.exists():
        os.chdir(BASE_DIR)
        from db.init_db import init_db
        init_db()
    yield

app = FastAPI(title="HRMS — 人事管理系统", lifespan=lifespan)

# ── Jinja2 模板引擎 ──
_jinja_env = jinja2.Environment(
    loader=jinja2.FileSystemLoader(str(TEMPLATE_DIR)),
    autoescape=True,
)


def render(name: str, **context) -> str:
    template = _jinja_env.get_template(name)
    return template.render(**context)


# ── 工具：当前用户注入 ──

async def _get_current_user(request: Request) -> dict | None:
    user = await require_login(request)
    if user:
        return {"username": user["username"], "display_name": user["display_name"], "role": user["role"]}
    return None


# ── 登录/登出 ──

@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request):
    user = await require_login(request)
    if user:
        return RedirectResponse(url="/", status_code=303)
    error = request.query_params.get("error")
    return HTMLResponse(render("login.html", error=error))


@app.post("/login")
async def login(request: Request, response: Response):
    form = await request.form()
    username = form.get("username", "").strip()
    password = form.get("password", "").strip()

    pw_hash = hashlib.sha256(password.encode()).hexdigest()
    async with aiosqlite.connect(str(DB_PATH)) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            "SELECT username, display_name, role, active FROM users WHERE username=? AND password=?",
            (username, pw_hash),
        )
        row = await cursor.fetchone()

    if row is None or row["active"] == 0:
        return RedirectResponse(url="/login?error=1", status_code=303)

    token = make_token()
    _active_tokens[token] = {
        "username": row["username"],
        "display_name": row["display_name"],
        "role": row["role"],
    }
    resp = RedirectResponse(url="/", status_code=303)
    resp.set_cookie(key="session", value=token, max_age=86400 * 7, httponly=True, samesite="lax")
    return resp


@app.get("/logout")
async def logout(request: Request):
    token = request.cookies.get("session")
    if token:
        _active_tokens.pop(token, None)
    resp = RedirectResponse(url="/login", status_code=303)
    resp.delete_cookie("session")
    return resp


# ── 页面路由（需登录） ──

@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    user = await require_login(request)
    if user is None:
        return RedirectResponse(url="/login", status_code=303)

    async with aiosqlite.connect(str(DB_PATH)) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            "SELECT id, employee_id, name, department, position, status, phone, hire_date, resign_date, admin_dept, tech_dept "
            "FROM employees WHERE status != '离职' ORDER BY updated_at DESC"
        )
        employees = await cursor.fetchall()
        total_all = (await db.execute_fetchall("SELECT COUNT(*) as c FROM employees"))[0][0]
        total_inactive = (await db.execute_fetchall(
            "SELECT COUNT(*) as c FROM employees WHERE status='离职'"
        ))[0][0]
    return HTMLResponse(render(
        "index.html", request=request, employees=[dict(e) for e in employees],
        current_user=user, total_all=total_all, total_inactive=total_inactive,
    ))


@app.get("/archived", response_class=HTMLResponse)
async def archived_list(request: Request):
    """离职人员列表"""
    user = await require_login(request)
    if user is None:
        return RedirectResponse(url="/login", status_code=303)
    if user["role"] not in ("admin", "editor"):
        raise HTTPException(403, "权限不足")

    async with aiosqlite.connect(str(DB_PATH)) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            "SELECT id, employee_id, name, department, position, status, phone, resign_date, resign_reason "
            "FROM employees WHERE status='离职' ORDER BY resign_date DESC, updated_at DESC"
        )
        employees = await cursor.fetchall()
    return HTMLResponse(render(
        "archived.html", request=request, employees=[dict(e) for e in employees],
        current_user=user,
    ))


@app.get("/add", response_class=HTMLResponse)
async def add_form(request: Request):
    user = await require_login(request)
    if user is None:
        return RedirectResponse(url="/login", status_code=303)
    if user["role"] not in ("admin", "editor"):
        raise HTTPException(403, "权限不足")
    return HTMLResponse(render("form.html", request=request, employee=None, current_user=user))


@app.get("/edit/{employee_id}", response_class=HTMLResponse)
async def edit_form(request: Request, employee_id: str):
    user = await require_login(request)
    if user is None:
        return RedirectResponse(url="/login", status_code=303)
    if user["role"] not in ("admin", "editor"):
        raise HTTPException(403, "权限不足")

    async with aiosqlite.connect(str(DB_PATH)) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT * FROM employees WHERE employee_id = ?", (employee_id,))
        emp = await cursor.fetchone()
    if not emp:
        raise HTTPException(404, "员工不存在")
    return HTMLResponse(render("form.html", request=request, employee=dict(emp), current_user=user))


@app.get("/view/{employee_id}", response_class=HTMLResponse)
async def view_employee(request: Request, employee_id: str):
    user = await require_login(request)
    if user is None:
        return RedirectResponse(url="/login", status_code=303)

    async with aiosqlite.connect(str(DB_PATH)) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT * FROM employees WHERE employee_id = ?", (employee_id,))
        emp = await cursor.fetchone()
    if not emp:
        raise HTTPException(404, "员工不存在")
    return HTMLResponse(render("view.html", request=request, employee=dict(emp), current_user=user))


# ── 用户管理页面（仅 admin） ──

@app.get("/admin/users", response_class=HTMLResponse)
async def admin_users(request: Request):
    user = await require_login(request)
    if user is None:
        return RedirectResponse(url="/login", status_code=303)
    if user["role"] != "admin":
        raise HTTPException(403, "权限不足")

    async with aiosqlite.connect(str(DB_PATH)) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            "SELECT id, username, display_name, role, active, created_at FROM users ORDER BY id"
        )
        users = await cursor.fetchall()
    return HTMLResponse(render("admin_users.html", request=request, users=[dict(u) for u in users], current_user=user))


# ── 个人账户页面（所有登录用户可见） ──

@app.get("/account", response_class=HTMLResponse)
async def account_page(request: Request):
    user = await require_login(request)
    if user is None:
        return RedirectResponse(url="/login", status_code=303)
    return HTMLResponse(render("account.html", request=request, current_user=user))


# ── 修改密码 API（当前登录用户修改自己的密码） ──

@app.post("/api/account/change-password")
async def change_password(request: Request):
    user_info = await require_login(request)
    if user_info is None:
        raise HTTPException(401, "未登录")

    body = await request.json()
    old_pw = body.get("old_password", "")
    new_pw = body.get("new_password", "")

    if len(new_pw) < 6:
        raise HTTPException(400, "新密码至少6个字符")

    old_hash = hashlib.sha256(old_pw.encode()).hexdigest()
    new_hash = hashlib.sha256(new_pw.encode()).hexdigest()

    async with aiosqlite.connect(str(DB_PATH)) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            "SELECT id FROM users WHERE username=? AND password=?",
            (user_info["username"], old_hash),
        )
        row = await cursor.fetchone()
        if not row:
            raise HTTPException(400, "原密码不正确")

        await db.execute("UPDATE users SET password=? WHERE id=?", (new_hash, row["id"]))
        await db.commit()

    return {"ok": True, "message": "密码已修改"}


@app.get("/api/me")
async def api_me(request: Request):
    """返回当前登录用户信息"""
    user = await require_login(request)
    if user is None:
        raise HTTPException(401, "未登录")

    async with aiosqlite.connect(str(DB_PATH)) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            "SELECT id, username, display_name, role, created_at FROM users WHERE username=?",
            (user["username"],),
        )
        row = await cursor.fetchone()

    if not row:
        raise HTTPException(404, "用户不存在")
    return {
        "id": row["id"],
        "username": row["username"],
        "display_name": row["display_name"],
        "role": row["role"],
        "created_at": row["created_at"],
    }

@app.post("/api/employees")
async def create_employee(request: Request, data: EmployeeCreate):
    user = await require_login(request)
    if user is None:
        raise HTTPException(401, "未登录")
    if user["role"] not in ("admin", "editor"):
        raise HTTPException(403, "权限不足")

    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    fields_str = ", ".join(_ALL_EMPLOYEE_FIELDS)
    placeholders = ", ".join("?" for _ in _ALL_EMPLOYEE_FIELDS)
    values = tuple(getattr(data, f) for f in _ALL_EMPLOYEE_FIELDS) + (now, now)

    async with aiosqlite.connect(str(DB_PATH)) as db:
        sql = f"INSERT INTO employees ({fields_str}, created_at, updated_at) VALUES ({placeholders}, ?, ?)"
        try:
            await db.execute(sql, values)
            await db.commit()
        except aiosqlite.IntegrityError:
            raise HTTPException(400, f"工号 {data.employee_id} 已存在")
    return {"ok": True}


@app.put("/api/employees/{employee_id}")
async def update_employee(request: Request, employee_id: str, data: EmployeeUpdate):
    user = await require_login(request)
    if user is None:
        raise HTTPException(401, "未登录")
    if user["role"] not in ("admin", "editor"):
        raise HTTPException(403, "权限不足")

    fields = data.model_dump(exclude_none=True)
    if not fields:
        raise HTTPException(400, "没有提供要更新的字段")

    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    fields["updated_at"] = now

    set_clause = ", ".join(f"{k} = ?" for k in fields)
    values = list(fields.values()) + [employee_id]

    async with aiosqlite.connect(str(DB_PATH)) as db:
        cursor = await db.execute(
            f"UPDATE employees SET {set_clause} WHERE employee_id = ?",
            values,
        )
        await db.commit()
        if cursor.rowcount == 0:
            raise HTTPException(404, "员工不存在")
    return {"ok": True}


@app.delete("/api/employees/{employee_id}")
async def delete_employee(request: Request, employee_id: str):
    user = await require_login(request)
    if user is None:
        raise HTTPException(401, "未登录")
    if user["role"] not in ("admin", "editor"):
        raise HTTPException(403, "权限不足")

    async with aiosqlite.connect(str(DB_PATH)) as db:
        cursor = await db.execute("DELETE FROM employees WHERE employee_id = ?", (employee_id,))
        await db.commit()
        if cursor.rowcount == 0:
            raise HTTPException(404, "员工不存在")
    return {"ok": True}


@app.post("/api/employees/{employee_id}/archive")
async def archive_employee(request: Request, employee_id: str):
    user = await require_login(request)
    if user is None:
        raise HTTPException(401, "未登录")
    if user["role"] not in ("admin", "editor"):
        raise HTTPException(403, "权限不足")

    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    async with aiosqlite.connect(str(DB_PATH)) as db:
        cursor = await db.execute(
            "UPDATE employees SET status='离职', resign_date=?, updated_at=? WHERE employee_id=?",
            (now[:10], now, employee_id),
        )
        await db.commit()
        if cursor.rowcount == 0:
            raise HTTPException(404, "员工不存在")
    return {"ok": True}


@app.get("/api/employees/export")
async def export_excel(request: Request):
    """导出员工信息为 Excel (.xlsx)，支持 ?fields= 参数选择字段"""
    user = await require_login(request)
    if user is None:
        raise HTTPException(401, "未登录")
    if user["role"] not in ("admin", "editor"):
        raise HTTPException(403, "权限不足")

    selected_fields = _ALL_EMPLOYEE_FIELDS[:]
    if request.query_params.get("fields"):
        chosen = [f.strip() for f in request.query_params["fields"].split(",") if f.strip()]
        valid = [f for f in chosen if f in _ALL_EMPLOYEE_FIELDS]
        if valid:
            selected_fields = valid

    async with aiosqlite.connect(str(DB_PATH)) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT * FROM employees ORDER BY department, employee_id")
        rows = await cursor.fetchall()

    if not rows:
        raise HTTPException(404, "没有员工数据可导出")

    import io
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "员工档案"

    LABELS = {
        "employee_id": "工号", "name": "姓名", "gender": "性别",
        "birth_date": "出生日期", "id_card": "身份证号",
        "phone": "手机", "email": "邮箱",
        "department": "部门", "position": "职务",
        "admin_dept": "行政部门（多选）", "admin_position": "行政职务（多选）",
        "admin_level": "行政级别（多选）", "tech_dept": "技术部门（多选）",
        "tech_position": "技术职务（多选）",
        "hire_date": "入职日期", "employment_type": "用工形式",
        "political_status": "政治面貌", "party_date": "入党/团日期",
        "education": "学历", "school": "毕业院校", "major": "专业",
        "qualification": "职称",
        "professional_qualification": "执业资格",
        "qualification_date": "执业资格取得时间",
        "title_date": "职称取得时间",
        "practice_cert_no": "执业证书编号", "register_cert_no": "注册证书编号",
        "practice_scope": "执业范围",
        "emergency_contact": "紧急联系人", "emergency_phone": "紧急联系电话",
        "status": "在职状态", "resign_date": "离职日期", "resign_reason": "离职原因",
        "remarks": "备注",
        "bank_name": "开户行", "branch_name": "支行",
        "card_number": "银行卡号", "cardholder": "持卡人", "card_effective_date": "工资卡生效日期",
    }

    fields = selected_fields
    ws.append([LABELS.get(f, f) for f in fields])

    for row in rows:
        ws.append([row[f] or "" for f in fields])

    for col_idx, f in enumerate(fields, 1):
        label = LABELS.get(f, f)
        max_len = max(len(label), 12)
        ws.column_dimensions[openpyxl.utils.get_column_letter(col_idx)].width = min(max_len + 4, 30)

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)

    now_str = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"employees_{now_str}.xlsx"
    import urllib.parse
    encoded_name = urllib.parse.quote(f"员工档案_{now_str}.xlsx")
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename=\"{filename}\"; filename*=UTF-8''{encoded_name}"},
    )


# ── 用户管理 API（仅 admin） ──

@app.get("/api/admin/users")
async def api_list_users(request: Request):
    user = await require_login(request)
    if user is None or user["role"] != "admin":
        raise HTTPException(403, "权限不足")

    async with aiosqlite.connect(str(DB_PATH)) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            "SELECT id, username, display_name, role, active, created_at FROM users ORDER BY id"
        )
        rows = await cursor.fetchall()
    return [dict(r) for r in rows]


@app.post("/api/admin/users")
async def api_create_user(request: Request, data: UserCreate):
    user = await require_login(request)
    if user is None or user["role"] != "admin":
        raise HTTPException(403, "权限不足")

    if not data.username or len(data.username) < 2:
        raise HTTPException(400, "用户名至少2个字符")
    if len(data.password) < 6:
        raise HTTPException(400, "密码至少6个字符")
    if data.role not in ("admin", "editor", "viewer"):
        raise HTTPException(400, "角色无效，必须为 admin/editor/viewer")

    pw_hash = hashlib.sha256(data.password.encode()).hexdigest()
    async with aiosqlite.connect(str(DB_PATH)) as db:
        try:
            await db.execute(
                "INSERT INTO users (username, password, display_name, role) VALUES (?, ?, ?, ?)",
                (data.username, pw_hash, data.display_name or data.username, data.role),
            )
            await db.commit()
        except aiosqlite.IntegrityError:
            raise HTTPException(400, f"用户名 '{data.username}' 已存在")
    return {"ok": True}


@app.put("/api/admin/users/{user_id}")
async def api_update_user(request: Request, user_id: int, data: UserUpdate):
    user = await require_login(request)
    if user is None or user["role"] != "admin":
        raise HTTPException(403, "权限不足")

    async with aiosqlite.connect(str(DB_PATH)) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT username FROM users WHERE id=?", (user_id,))
        existing = await cursor.fetchone()
        if not existing:
            raise HTTPException(404, "用户不存在")

        # 禁止 admin 自降权限
        if existing["username"] == "admin" and data.role is not None and data.role != "admin":
            raise HTTPException(400, "不能修改超级管理员的角色")

        updates = {}
        if data.password:
            updates["password"] = hashlib.sha256(data.password.encode()).hexdigest()
        if data.display_name is not None:
            updates["display_name"] = data.display_name
        if data.role is not None:
            updates["role"] = data.role
        if data.active is not None:
            updates["active"] = data.active

        if updates:
            set_clause = ", ".join(f"{k}=?" for k in updates)
            values = list(updates.values()) + [user_id]
            await db.execute(f"UPDATE users SET {set_clause} WHERE id=?", values)
            await db.commit()
    return {"ok": True}


@app.delete("/api/admin/users/{user_id}")
async def api_delete_user(request: Request, user_id: int):
    user = await require_login(request)
    if user is None or user["role"] != "admin":
        raise HTTPException(403, "权限不足")

    async with aiosqlite.connect(str(DB_PATH)) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT username FROM users WHERE id=?", (user_id,))
        existing = await cursor.fetchone()
        if not existing:
            raise HTTPException(404, "用户不存在")
        if existing["username"] == "admin":
            raise HTTPException(400, "不能删除超级管理员")

        await db.execute("DELETE FROM users WHERE id=?", (user_id,))
        await db.commit()
    return {"ok": True, "deleted": existing["username"]}


# ═══════════════════════════════════════════
# 合同管理
# ═══════════════════════════════════════════

from contract_templates.contracts_template import TEMPLATES, render_contract

CONTRACT_TYPES = ["固定期限合同", "无固定期限合同", "返聘合同", "劳务派遣合同", "无合同"]


class ContractCreate(BaseModel):
    employee_id: str
    contract_type: str
    start_date: str
    end_date: Optional[str] = None
    probation_start: Optional[str] = None
    probation_end: Optional[str] = None
    work_hours_weekly: Optional[str] = "40"
    probation_salary: Optional[str] = None
    formal_salary: Optional[str] = None
    position: Optional[str] = None
    status: Optional[str] = "生效"
    notes: Optional[str] = None


class ContractUpdate(BaseModel):
    contract_type: Optional[str] = None
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    probation_start: Optional[str] = None
    probation_end: Optional[str] = None
    work_hours_weekly: Optional[str] = None
    probation_salary: Optional[str] = None
    formal_salary: Optional[str] = None
    position: Optional[str] = None
    status: Optional[str] = None
    notes: Optional[str] = None


# ── 注入 Jinja2 环境 ──
# 复用模块级 _jinja_env

# ── 列表 ──
@app.get("/contracts", response_class=HTMLResponse)
async def contracts_list(request: Request):
    user = await require_login(request)
    if user is None:
        return RedirectResponse(url="/login")

    search = request.query_params.get("q", "")
    status_filter = request.query_params.get("status", "")

    async with aiosqlite.connect(str(DB_PATH)) as db:
        db.row_factory = aiosqlite.Row
        sql = """SELECT c.*, e.name as emp_name, e.department as emp_dept,
                 e.employment_type as emp_type
                 FROM contracts c
                 LEFT JOIN employees e ON c.employee_id = e.employee_id
                 WHERE 1=1"""
        params = []
        if search:
            sql += " AND (c.employee_id LIKE ? OR e.name LIKE ?)"
            params.extend([f"%{search}%", f"%{search}%"])
        if status_filter:
            sql += " AND c.status=?"
            params.append(status_filter)
        sql += " ORDER BY c.created_at DESC"
        cursor = await db.execute(sql, params)
        rows = await cursor.fetchall()

    contracts = [dict(r) for r in rows]
    now = datetime.now().strftime("%Y-%m-%d")

    return HTMLResponse(
        _jinja_env.get_template("contracts_list.html").render(
            contracts=contracts,
            current_user=user,
            query=search,
            status_filter=status_filter,
            contract_types=CONTRACT_TYPES,
            now=now,
        )
    )


# ── 新增 ──
@app.get("/contracts/add", response_class=HTMLResponse)
async def contracts_add_page(request: Request):
    user = await require_login(request)
    if user is None or user["role"] not in ("admin", "editor"):
        return RedirectResponse(url="/login")
    return HTMLResponse(
        _jinja_env.get_template("contract_form.html").render(
            current_user=user, contract=None, employees=[], contract_types=CONTRACT_TYPES
        )
    )


@app.get("/contracts/add/{employee_id}", response_class=HTMLResponse)
async def contracts_add_for_employee(request: Request, employee_id: str):
    """为指定员工新增合同（预填员工信息）"""
    user = await require_login(request)
    if user is None or user["role"] not in ("admin", "editor"):
        return RedirectResponse(url="/login")

    async with aiosqlite.connect(str(DB_PATH)) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT * FROM employees WHERE employee_id=?", (employee_id,))
        emp = await cursor.fetchone()

    if not emp:
        raise HTTPException(404, "员工不存在")

    return HTMLResponse(
        _jinja_env.get_template("contract_form.html").render(
            current_user=user, contract=None, employees=[dict(emp)], contract_types=CONTRACT_TYPES
        )
    )


@app.post("/api/contracts")
async def api_create_contract(request: Request, data: ContractCreate):
    user = await require_login(request)
    if user is None or user["role"] not in ("admin", "editor"):
        raise HTTPException(403, "权限不足")

    if data.contract_type not in CONTRACT_TYPES:
        raise HTTPException(400, f"无效的合同类型: {data.contract_type}")

    async with aiosqlite.connect(str(DB_PATH)) as db:
        await db.execute(
            """INSERT INTO contracts
               (employee_id, contract_type, start_date, end_date,
                probation_start, probation_end, work_hours_weekly,
                probation_salary, formal_salary, position, status, notes)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (data.employee_id, data.contract_type, data.start_date, data.end_date,
             data.probation_start, data.probation_end, data.work_hours_weekly,
             data.probation_salary, data.formal_salary, data.position, data.status, data.notes),
        )
        await db.commit()
        cid = await db.execute("SELECT last_insert_rowid()")
        row = await cid.fetchone()
        contract_id = row[0]
        # 同步更新员工表的合同类型
        await db.execute("UPDATE employees SET contract_type = ? WHERE employee_id = ?",
                         (data.contract_type, data.employee_id))
        await db.commit()
    return {"ok": True, "id": contract_id}


# ── 详情 ──
@app.get("/contracts/{contract_id}", response_class=HTMLResponse)
async def contracts_view(request: Request, contract_id: int):
    user = await require_login(request)
    if user is None:
        return RedirectResponse(url="/login")

    async with aiosqlite.connect(str(DB_PATH)) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            """SELECT c.*, e.name as emp_name, e.id_card, e.phone, e.department as emp_dept,
                      e.position as emp_position, e.employment_type as emp_type
               FROM contracts c
               LEFT JOIN employees e ON c.employee_id = e.employee_id
               WHERE c.id=?""",
            (contract_id,),
        )
        c = await cursor.fetchone()

    if not c:
        raise HTTPException(404, "合同不存在")

    contract = dict(c)

    # 渲染完整合同文本
    rendered = render_contract(contract["contract_type"], {
        "name": contract.get("emp_name") or "",
        "phone": contract.get("phone") or "",
        "id_card": contract.get("id_card") or "",
        "position": contract.get("position") or contract.get("emp_position") or "",
        "employment_type": contract.get("emp_type") or "",
        "start_date": contract.get("start_date") or "",
        "end_date": contract.get("end_date") or "",
        "probation_start": contract.get("probation_start") or "",
        "probation_end": contract.get("probation_end") or "",
        "work_hours_weekly": contract.get("work_hours_weekly") or "40",
        "probation_salary": contract.get("probation_salary") or "",
        "formal_salary": contract.get("formal_salary") or "",
        "signed_date": contract.get("created_at", "")[:10],
        "pay_day": "15",
    })

    return HTMLResponse(
        _jinja_env.get_template("contract_view.html").render(
            current_user=user,
            contract=contract,
            rendered_contract=rendered,
            contract_types=CONTRACT_TYPES,
            now=datetime.now().strftime("%Y-%m-%d"),
        )
    )


# ── 编辑 ──
@app.get("/contracts/{contract_id}/edit", response_class=HTMLResponse)
async def contracts_edit_page(request: Request, contract_id: int):
    user = await require_login(request)
    if user is None or user["role"] not in ("admin", "editor"):
        return RedirectResponse(url="/login")

    async with aiosqlite.connect(str(DB_PATH)) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT * FROM contracts WHERE id=?", (contract_id,))
        c = await cursor.fetchone()

    if not c:
        raise HTTPException(404, "合同不存在")

    return HTMLResponse(
        _jinja_env.get_template("contract_form.html").render(
            current_user=user, contract=dict(c), employees=[], contract_types=CONTRACT_TYPES, edit_mode=True
        )
    )


@app.put("/api/contracts/{contract_id}")
async def api_update_contract(request: Request, contract_id: int, data: ContractUpdate):
    user = await require_login(request)
    if user is None or user["role"] not in ("admin", "editor"):
        raise HTTPException(403, "权限不足")

    updates = data.model_dump(exclude_none=True)
    if not updates:
        return {"ok": True}

    # 自动更新 updated_at
    updates["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    set_clause = ", ".join(f"{k}=?" for k in updates)
    values = list(updates.values()) + [contract_id]
    async with aiosqlite.connect(str(DB_PATH)) as db:
        await db.execute(f"UPDATE contracts SET {set_clause} WHERE id=?", values)
        await db.commit()
        # 如果更新了合同类型，同步到员工表
        if "contract_type" in updates:
            cur = await db.execute("SELECT employee_id FROM contracts WHERE id=?", (contract_id,))
            row = await cur.fetchone()
            if row:
                await db.execute("UPDATE employees SET contract_type = ? WHERE employee_id = ?",
                                 (updates["contract_type"], row["employee_id"]))
                await db.commit()
    return {"ok": True}


# ── 删除 ──
@app.delete("/api/contracts/{contract_id}")
async def api_delete_contract(request: Request, contract_id: int):
    user = await require_login(request)
    if user is None or user["role"] not in ("admin", "editor"):
        raise HTTPException(403, "权限不足")

    async with aiosqlite.connect(str(DB_PATH)) as db:
        await db.execute("DELETE FROM contracts WHERE id=?", (contract_id,))
        await db.commit()
    return {"ok": True}


# ── 导出合同文本 ──
@app.get("/api/contracts/{contract_id}/export")
async def api_export_contract_text(request: Request, contract_id: int):
    user = await require_login(request)
    if user is None:
        raise HTTPException(403, "请先登录")

    async with aiosqlite.connect(str(DB_PATH)) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            """SELECT c.*, e.name as emp_name, e.id_card, e.phone,
                      e.position as emp_position, e.employment_type as emp_type
               FROM contracts c
               LEFT JOIN employees e ON c.employee_id = e.employee_id
               WHERE c.id=?""",
            (contract_id,),
        )
        c = await cursor.fetchone()

    if not c:
        raise HTTPException(404, "合同不存在")

    contract = dict(c)
    rendered = render_contract(contract["contract_type"], {
        "name": contract.get("emp_name") or "",
        "phone": contract.get("phone") or "",
        "id_card": contract.get("id_card") or "",
        "position": contract.get("position") or contract.get("emp_position") or "",
        "employment_type": contract.get("emp_type") or "",
        "start_date": contract.get("start_date") or "",
        "end_date": contract.get("end_date") or "",
        "probation_start": contract.get("probation_start") or "",
        "probation_end": contract.get("probation_end") or "",
        "work_hours_weekly": contract.get("work_hours_weekly") or "40",
        "probation_salary": contract.get("probation_salary") or "",
        "formal_salary": contract.get("formal_salary") or "",
        "signed_date": contract.get("created_at", "")[:10],
        "pay_day": "15",
    })

    filename_raw = f"{contract['contract_type']}_{contract['employee_id']}.txt"
    # 只用 RFC 5987 编码的 filename*=，去掉回退的 filename= 以避免 latin-1 编码问题
    from urllib.parse import quote
    filename_encoded = quote(filename_raw, safe='')
    return Response(
        content=rendered,
        media_type="text/plain; charset=utf-8",
        headers={
            "Content-Disposition": f"attachment; filename*=utf-8''{filename_encoded}"
        },
    )


# ═══════════════════════════════════════════════
# 薪酬管理
# ═══════════════════════════════════════════════

import json

# ── 数据校验模型 ──

class SalaryStandardCreate(BaseModel):
    employee_id: str
    base_salary: float = 0
    social_base: float = 0
    social_rate: float = 0.08
    housing_fund_base: float = 0
    housing_fund_rate: float = 0.05
    allow_admin: float = 0
    allow_position: float = 0
    allow_skill: float = 0
    allow_seniority: float = 0
    allow_special: float = 0
    allow_other: float = 0
    notes: Optional[str] = None


class SalaryStandardUpdate(BaseModel):
    base_salary: Optional[float] = None
    social_base: Optional[float] = None
    social_rate: Optional[float] = None
    housing_fund_base: Optional[float] = None
    housing_fund_rate: Optional[float] = None
    allow_admin: Optional[float] = None
    allow_position: Optional[float] = None
    allow_skill: Optional[float] = None
    allow_seniority: Optional[float] = None
    allow_special: Optional[float] = None
    allow_other: Optional[float] = None
    notes: Optional[str] = None


class SalaryDetailUpdate(BaseModel):
    """工资明细编辑（只允许编辑非汇总列，且确认/发放后不可编辑）"""
    base_salary: Optional[float] = None
    allow_admin: Optional[float] = None
    allow_position: Optional[float] = None
    allow_skill: Optional[float] = None
    allow_seniority: Optional[float] = None
    allow_special: Optional[float] = None
    allow_other: Optional[float] = None
    allow_other_json: Optional[str] = None
    attend_meal: Optional[float] = None
    attend_field: Optional[float] = None
    attend_overtime: Optional[float] = None
    attend_extra: Optional[float] = None
    perf_public_health: Optional[float] = None
    perf_other: Optional[float] = None
    deduct_attend: Optional[float] = None
    deduct_social: Optional[float] = None
    deduct_housing: Optional[float] = None
    deduct_other: Optional[float] = None
    deduct_other_json: Optional[str] = None


SALARY_STATUSES = ["draft", "confirmed", "paid"]


def _recalc_detail(d: dict) -> dict:
    """重新计算工资明细的汇总列，原地修改并返回"""
    allowances = (d.get("allow_admin", 0) + d.get("allow_position", 0)
                  + d.get("allow_skill", 0) + d.get("allow_seniority", 0)
                  + d.get("allow_special", 0) + d.get("allow_other", 0))
    attends = (d.get("attend_meal", 0) + d.get("attend_field", 0)
               + d.get("attend_overtime", 0) + d.get("attend_extra", 0))
    perfs = d.get("perf_public_health", 0) + d.get("perf_other", 0)
    d["total_gross"] = d.get("base_salary", 0) + allowances + attends + perfs
    d["total_deduct"] = (d.get("deduct_attend", 0) + d.get("deduct_social", 0)
                         + d.get("deduct_housing", 0) + d.get("deduct_other", 0))
    d["total_net"] = d["total_gross"] - d["total_deduct"]
    return d


async def _recalc_sheet(sheet_id: int):
    """重新计算工资表的汇总数据"""
    async with aiosqlite.connect(str(DB_PATH)) as db:
        cur = await db.execute(
            "SELECT COUNT(*), COALESCE(SUM(total_gross),0), COALESCE(SUM(total_deduct),0), COALESCE(SUM(total_net),0) "
            "FROM salary_details WHERE sheet_id=?", (sheet_id,)
        )
        row = await cur.fetchone()
        await db.execute(
            "UPDATE salary_sheets SET total_gross=?, total_deduct=?, total_net=?, employee_count=?, updated_at=datetime('now','localtime') WHERE id=?",
            (row[1], row[2], row[3], row[0], sheet_id)
        )
        await db.commit()


# ── 薪资标准管理页面 ──

@app.get("/salary/standards", response_class=HTMLResponse)
async def salary_standards_page(request: Request):
    user = await require_login(request)
    if user is None:
        return RedirectResponse(url="/login")
    async with aiosqlite.connect(str(DB_PATH)) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            """SELECT s.*, e.name as emp_name, e.department as emp_dept
               FROM salary_standards s
               LEFT JOIN employees e ON s.employee_id = e.employee_id
               ORDER BY e.department, e.name"""
        )
        rows = await cursor.fetchall()
        # 所有在职员工（用于选择新增）
        emp_cursor = await db.execute(
            "SELECT employee_id, name, department FROM employees WHERE status != '离职' ORDER BY name"
        )
        all_emps = await emp_cursor.fetchall()
    return HTMLResponse(render(
        "salary_standards.html", request=request, current_user=user,
        standards=[dict(r) for r in rows],
        all_employees=[dict(e) for e in all_emps],
    ))


@app.get("/salary/standards/data")
async def api_salary_standards(request: Request):
    user = await require_login(request)
    if user is None:
        raise HTTPException(401, "未登录")
    async with aiosqlite.connect(str(DB_PATH)) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            """SELECT s.*, e.name as emp_name, e.department as emp_dept
               FROM salary_standards s
               LEFT JOIN employees e ON s.employee_id = e.employee_id
               ORDER BY e.department, e.name"""
        )
        rows = await cursor.fetchall()
    return [dict(r) for r in rows]


@app.post("/api/salary/standards")
async def api_create_standard(request: Request, data: SalaryStandardCreate):
    user = await require_login(request)
    if user is None or user["role"] not in ("admin", "editor"):
        raise HTTPException(403, "权限不足")

    # 检查员工存在且非离职
    async with aiosqlite.connect(str(DB_PATH)) as db:
        cur = await db.execute("SELECT status FROM employees WHERE employee_id=?", (data.employee_id,))
        emp = await cur.fetchone()
        if not emp:
            raise HTTPException(400, "员工不存在")
        if emp[0] == "离职":
            raise HTTPException(400, "离职员工不能设置薪资标准")

        try:
            await db.execute(
                """INSERT INTO salary_standards
                   (employee_id, base_salary, social_base, social_rate,
                    housing_fund_base, housing_fund_rate,
                    allow_admin, allow_position, allow_skill, allow_seniority,
                    allow_special, allow_other, notes)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (data.employee_id, data.base_salary, data.social_base, data.social_rate,
                 data.housing_fund_base, data.housing_fund_rate,
                 data.allow_admin, data.allow_position, data.allow_skill, data.allow_seniority,
                 data.allow_special, data.allow_other, data.notes),
            )
            await db.commit()
        except aiosqlite.IntegrityError:
            raise HTTPException(400, "该员工已有薪资标准")
    return {"ok": True}


@app.put("/api/salary/standards/{standard_id}")
async def api_update_standard(request: Request, standard_id: int, data: SalaryStandardUpdate):
    user = await require_login(request)
    if user is None or user["role"] not in ("admin", "editor"):
        raise HTTPException(403, "权限不足")

    updates = data.model_dump(exclude_none=True)
    if not updates:
        return {"ok": True}
    updates["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    set_clause = ", ".join(f"{k}=?" for k in updates)
    values = list(updates.values()) + [standard_id]
    async with aiosqlite.connect(str(DB_PATH)) as db:
        await db.execute(f"UPDATE salary_standards SET {set_clause} WHERE id=?", values)
        await db.commit()
    return {"ok": True}


@app.delete("/api/salary/standards/{standard_id}")
async def api_delete_standard(request: Request, standard_id: int):
    user = await require_login(request)
    if user is None or user["role"] not in ("admin", "editor"):
        raise HTTPException(403, "权限不足")
    async with aiosqlite.connect(str(DB_PATH)) as db:
        await db.execute("DELETE FROM salary_standards WHERE id=?", (standard_id,))
        await db.commit()
    return {"ok": True}


# ── 工资表页面 ──

@app.get("/salary", response_class=HTMLResponse)
async def salary_sheets_page(request: Request):
    user = await require_login(request)
    if user is None:
        return RedirectResponse(url="/login")
    from datetime import datetime
    now = datetime.now()
    async with aiosqlite.connect(str(DB_PATH)) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT * FROM salary_sheets ORDER BY year DESC, month DESC")
        rows = await cursor.fetchall()
    return HTMLResponse(render(
        "salary_list.html", request=request, current_user=user,
        sheets=[dict(r) for r in rows],
        current_year=now.year, current_month=now.month,
    ))


@app.get("/salary/data")
async def api_salary_sheets(request: Request):
    user = await require_login(request)
    if user is None:
        raise HTTPException(401, "未登录")
    async with aiosqlite.connect(str(DB_PATH)) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT * FROM salary_sheets ORDER BY year DESC, month DESC")
        rows = await cursor.fetchall()
    return [dict(r) for r in rows]


@app.post("/api/salary/sheets")
async def api_create_sheet(request: Request):
    """新建工资表：创建主表 + 从薪资标准和员工生成明细"""
    user = await require_login(request)
    if user is None or user["role"] not in ("admin", "editor"):
        raise HTTPException(403, "权限不足")

    body = await request.json()
    year = body.get("year")
    month = body.get("month")
    if not year or not month:
        raise HTTPException(400, "请指定年份和月份")

    now = datetime.now()
    y, m = int(year), int(month)

    async with aiosqlite.connect(str(DB_PATH)) as db:
        db.row_factory = aiosqlite.Row
        # 检查是否已存在
        cur = await db.execute("SELECT id, status FROM salary_sheets WHERE year=? AND month=?", (y, m))
        exist = await cur.fetchone()
        if exist:
            raise HTTPException(400, f"{y}年{m}月工资表已存在（状态：{exist[1]}）")

        # 创建主表
        cur = await db.execute(
            "INSERT INTO salary_sheets (year, month, status) VALUES (?,?, 'draft')", (y, m)
        )
        await db.commit()
        sheet_id = cur.lastrowid

        # 获取有薪资标准且在职的员工
        cur = await db.execute(
            """SELECT s.*, e.name as emp_name
               FROM salary_standards s
               JOIN employees e ON s.employee_id = e.employee_id
               WHERE e.status != '离职'
               ORDER BY e.department, e.name"""
        )
        standards = await cur.fetchall()

        if not standards:
            # 没有薪资标准也可以建空表
            pass

        # 为每人从标准复制生成明细
        for std in standards:
            detail = {
                "sheet_id": sheet_id,
                "employee_id": std["employee_id"],
                "base_salary": std["base_salary"],
                "allow_admin": std["allow_admin"],
                "allow_position": std["allow_position"],
                "allow_skill": std["allow_skill"],
                "allow_seniority": std["allow_seniority"],
                "allow_special": std["allow_special"],
                "allow_other": std["allow_other"],
                "allow_other_json": "[]",
                # 考勤、绩效从零开始（需要手动填）
                "attend_meal": 0, "attend_field": 0, "attend_overtime": 0, "attend_extra": 0,
                "perf_public_health": 0, "perf_other": 0,
                # 扣发默认只算社保/公积金（从标准自动计算）
                "deduct_attend": 0,
                "deduct_social": round(std["social_base"] * std["social_rate"], 2),
                "deduct_housing": round(std["housing_fund_base"] * std["housing_fund_rate"], 2),
                "deduct_other": 0,
                "deduct_other_json": "[]",
                "source": "from_standard",
            }
            _recalc_detail(detail)
            await db.execute(
                """INSERT INTO salary_details
                   (sheet_id, employee_id, base_salary,
                    allow_admin, allow_position, allow_skill, allow_seniority,
                    allow_special, allow_other, allow_other_json,
                    attend_meal, attend_field, attend_overtime, attend_extra,
                    perf_public_health, perf_other,
                    deduct_attend, deduct_social, deduct_housing,
                    deduct_other, deduct_other_json,
                    total_gross, total_deduct, total_net, source)
                   VALUES (?,?,?, ?,?,?,?,?,?,?, ?,?,?,?, ?,?, ?,?,?, ?,?, ?,?,?,?)""",
                (detail["sheet_id"], detail["employee_id"], detail["base_salary"],
                 detail["allow_admin"], detail["allow_position"], detail["allow_skill"], detail["allow_seniority"],
                 detail["allow_special"], detail["allow_other"], detail["allow_other_json"],
                 detail["attend_meal"], detail["attend_field"], detail["attend_overtime"], detail["attend_extra"],
                 detail["perf_public_health"], detail["perf_other"],
                 detail["deduct_attend"], detail["deduct_social"], detail["deduct_housing"],
                 detail["deduct_other"], detail["deduct_other_json"],
                 detail["total_gross"], detail["total_deduct"], detail["total_net"], detail["source"]),
            )
        await db.commit()

        # 重算汇总
        await _recalc_sheet(sheet_id)

    return {"ok": True, "id": sheet_id, "employee_count": len(standards)}


@app.get("/salary/{sheet_id}", response_class=HTMLResponse)
async def salary_sheet_edit(request: Request, sheet_id: int):
    """工资表编辑页面（含完整明细表格）"""
    user = await require_login(request)
    if user is None:
        return RedirectResponse(url="/login")

    async with aiosqlite.connect(str(DB_PATH)) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM salary_sheets WHERE id=?", (sheet_id,))
        sheet = await cur.fetchone()
        if not sheet:
            raise HTTPException(404, "工资表不存在")

        cur = await db.execute(
            """SELECT d.*, e.name as emp_name, e.department as emp_dept
               FROM salary_details d
               LEFT JOIN employees e ON d.employee_id = e.employee_id
               WHERE d.sheet_id=?
               ORDER BY e.department, e.name""",
            (sheet_id,),
        )
        details = await cur.fetchall()

    return HTMLResponse(render(
        "salary_edit.html", request=request, current_user=user,
        sheet=dict(sheet), details=[dict(d) for d in details],
    ))


@app.get("/api/salary/sheets/{sheet_id}/details")
async def api_sheet_details(request: Request, sheet_id: int):
    """获取某工资表的明细数据（API 供前端刷新用）"""
    user = await require_login(request)
    if user is None:
        raise HTTPException(401, "未登录")

    async with aiosqlite.connect(str(DB_PATH)) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM salary_sheets WHERE id=?", (sheet_id,))
        sheet = await cur.fetchone()
        if not sheet:
            raise HTTPException(404, "工资表不存在")

        cur = await db.execute(
            """SELECT d.*, e.name as emp_name, e.department as emp_dept
               FROM salary_details d
               LEFT JOIN employees e ON d.employee_id = e.employee_id
               WHERE d.sheet_id=?
               ORDER BY e.department, e.name""",
            (sheet_id,),
        )
        details = await cur.fetchall()

    return {
        "sheet": dict(sheet),
        "details": [dict(d) for d in details],
    }


@app.get("/api/salary/details/{detail_id}")
async def api_get_detail(request: Request, detail_id: int):
    """获取单条工资明细"""
    user = await require_login(request)
    if user is None:
        raise HTTPException(401, "未登录")

    async with aiosqlite.connect(str(DB_PATH)) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            """SELECT d.*, e.name as emp_name
               FROM salary_details d
               LEFT JOIN employees e ON d.employee_id = e.employee_id
               WHERE d.id=?""",
            (detail_id,),
        )
        detail = await cur.fetchone()
        if not detail:
            raise HTTPException(404, "明细不存在")
    return dict(detail)


@app.put("/api/salary/details/{detail_id}")
async def api_update_detail(request: Request, detail_id: int, data: SalaryDetailUpdate):
    """更新工资明细中的一项（编辑模式）"""
    user = await require_login(request)
    if user is None or user["role"] not in ("admin", "editor"):
        raise HTTPException(403, "权限不足")

    updates = data.model_dump(exclude_none=True)
    if not updates:
        return {"ok": True}

    async with aiosqlite.connect(str(DB_PATH)) as db:
        db.row_factory = aiosqlite.Row
        # 检查工资表状态
        cur = await db.execute(
            """SELECT s.status FROM salary_details d
               JOIN salary_sheets s ON d.sheet_id = s.id
               WHERE d.id=?""",
            (detail_id,),
        )
        row = await cur.fetchone()
        if not row:
            raise HTTPException(404, "明细不存在")
        if row["status"] != "draft":
            raise HTTPException(400, "已确认或已发放的工资表不可编辑")

        # 更新字段
        updates["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        set_clause = ", ".join(f"{k}=?" for k in updates)
        values = list(updates.values()) + [detail_id]
        await db.execute(f"UPDATE salary_details SET {set_clause} WHERE id=?", values)

        # 获取当前完整行用于重算
        cur = await db.execute("SELECT * FROM salary_details WHERE id=?", (detail_id,))
        detail = dict(await cur.fetchone())
        _recalc_detail(detail)

        await db.execute(
            """UPDATE salary_details SET total_gross=?, total_deduct=?, total_net=?, updated_at=datetime('now','localtime') WHERE id=?""",
            (detail["total_gross"], detail["total_deduct"], detail["total_net"], detail_id),
        )
        await db.commit()

        # 重算工资表汇总
        await _recalc_sheet(detail["sheet_id"])

    return {"ok": True, "detail": detail}


@app.post("/api/salary/sheets/{sheet_id}/confirm")
async def api_confirm_sheet(request: Request, sheet_id: int):
    """确认工资表（draft → confirmed）"""
    user = await require_login(request)
    if user is None or user["role"] != "admin":
        raise HTTPException(403, "仅管理员可确认工资表")

    async with aiosqlite.connect(str(DB_PATH)) as db:
        cur = await db.execute("SELECT status FROM salary_sheets WHERE id=?", (sheet_id,))
        row = await cur.fetchone()
        if not row:
            raise HTTPException(404, "工资表不存在")
        if row[0] != "draft":
            raise HTTPException(400, f"当前状态为 {row[0]}，无法确认")
        await db.execute(
            "UPDATE salary_sheets SET status='confirmed', updated_at=datetime('now','localtime') WHERE id=?",
            (sheet_id,),
        )
        await db.commit()
    return {"ok": True}


@app.post("/api/salary/sheets/{sheet_id}/unconfirm")
async def api_unconfirm_sheet(request: Request, sheet_id: int):
    """撤销确认（confirmed → draft，仅 admin）"""
    user = await require_login(request)
    if user is None or user["role"] != "admin":
        raise HTTPException(403, "权限不足")

    async with aiosqlite.connect(str(DB_PATH)) as db:
        cur = await db.execute("SELECT status FROM salary_sheets WHERE id=?", (sheet_id,))
        row = await cur.fetchone()
        if not row:
            raise HTTPException(404, "工资表不存在")
        if row[0] != "confirmed":
            raise HTTPException(400, f"当前状态为 {row[0]}，无法撤销确认")
        await db.execute(
            "UPDATE salary_sheets SET status='draft', updated_at=datetime('now','localtime') WHERE id=?",
            (sheet_id,),
        )
        await db.commit()
    return {"ok": True}


@app.post("/api/salary/sheets/{sheet_id}/pay")
async def api_pay_sheet(request: Request, sheet_id: int):
    """发放工资（confirmed → paid，仅 admin）"""
    user = await require_login(request)
    if user is None or user["role"] != "admin":
        raise HTTPException(403, "仅管理员可发放工资")

    async with aiosqlite.connect(str(DB_PATH)) as db:
        cur = await db.execute("SELECT status FROM salary_sheets WHERE id=?", (sheet_id,))
        row = await cur.fetchone()
        if not row:
            raise HTTPException(404, "工资表不存在")
        if row[0] != "confirmed":
            raise HTTPException(400, f"当前状态为 {row[0]}，无法发放")
        await db.execute(
            "UPDATE salary_sheets SET status='paid', updated_at=datetime('now','localtime') WHERE id=?",
            (sheet_id,),
        )
        await db.commit()
    return {"ok": True}


@app.delete("/api/salary/sheets/{sheet_id}")
async def api_delete_sheet(request: Request, sheet_id: int):
    """删除工资表（仅 draaft 状态可删）"""
    user = await require_login(request)
    if user is None or user["role"] not in ("admin", "editor"):
        raise HTTPException(403, "权限不足")

    async with aiosqlite.connect(str(DB_PATH)) as db:
        cur = await db.execute("SELECT status FROM salary_sheets WHERE id=?", (sheet_id,))
        row = await cur.fetchone()
        if not row:
            raise HTTPException(404, "工资表不存在")
        if row[0] != "draft":
            raise HTTPException(400, "只能删除草稿状态的工资表")
        # 级联删除明细（ON DELETE CASCADE）
        await db.execute("DELETE FROM salary_sheets WHERE id=?", (sheet_id,))
        await db.commit()
    return {"ok": True}
