from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import parse_qs

from fastapi import APIRouter, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.background import BackgroundTask

from energy_accounting.bootstrap import Application
from energy_accounting.domain import DomainError, EnergyType, Resident, Role

from .controller import UIController
from .html import notice_html, redirect_notice, shell, val
from .views import auth_page, page_response

ROOT = Path(__file__).resolve().parents[1]
COOKIE = 'energy_session'
router = APIRouter()


@asynccontextmanager
async def close_sessions(app):
    try:
        yield
    finally:
        for controller in app.state.sessions.values():
            controller.close()
        app.state.sessions.clear()


def create_app(database=ROOT / 'data' / 'energy.sqlite3'):
    app = FastAPI(title='ЭнергоУчёт', lifespan=close_sessions)
    app.state.database = database
    app.state.sessions = {}
    app.include_router(router)
    app.mount('/static', StaticFiles(directory=Path(__file__).with_name('static')), name='static')
    return app


async def read_form(request):
    return parse_qs((await request.body()).decode('utf-8'), keep_blank_values=True)


def session_for(request):
    return request.app.state.sessions.get(request.cookies.get(COOKIE))


def drop_session(request):
    controller = request.app.state.sessions.pop(request.cookies.get(COOKIE), None)
    if controller is not None:
        controller.close()


def sign_in(request, controller, token):
    drop_session(request)
    request.app.state.sessions[token] = controller
    response = RedirectResponse('/', 303)
    response.set_cookie(COOKIE, token, httponly=True, samesite='lax',
                        secure=request.url.scheme == 'https', max_age=28800)
    return response


@router.get('/', response_class=HTMLResponse)
async def home(request: Request):
    controller = session_for(request)
    if controller is None:
        return RedirectResponse('/login', 303)
    route = 'requests' if controller.system.session.user.role == Role.ADMINISTRATOR else 'dashboard'
    return page_response(controller, route, request)


@router.get('/login', response_class=HTMLResponse)
async def login_page(request: Request):
    if session_for(request):
        return RedirectResponse('/', 303)
    error = request.query_params.get('error', '')
    return auth_page(error, invalid=('email', 'password') if error else ())


@router.post('/login')
async def login(request: Request):
    form = await read_form(request)
    controller = UIController(Application(request.app.state.database))
    try:
        token = controller.authUseCase.login(val(form, 'email'), val(form, 'password'))
    except DomainError as error:
        controller.close()
        return redirect_notice('/login', str(error), True)
    return sign_in(request, controller, token)


@router.get('/register', response_class=HTMLResponse)
async def register_page(request: Request):
    return auth_page(request.query_params.get('error', ''), register=True)


@router.post('/register')
async def register(request: Request):
    form = await read_form(request)
    controller = UIController(Application(request.app.state.database))
    user = Resident(0, val(form, 'fullName'), val(form, 'email'), '', Role.RESIDENT, val(form, 'apartmentNumber'))
    try:
        controller.authUseCase.register(user, val(form, 'password'))
        token = controller.authUseCase.login(user.email, val(form, 'password'))
    except DomainError as error:
        controller.close()
        values = {key: val(form, key) for key in ('fullName', 'email', 'apartmentNumber')}
        return auth_page(str(error), register=True, values=values, invalid=error.fields)
    return sign_in(request, controller, token)


@router.post('/logout')
async def logout(request: Request):
    drop_session(request)
    response = RedirectResponse('/login', 303)
    response.delete_cookie(COOKIE)
    return response


async def page_route(request, route, role=None):
    controller = session_for(request)
    if controller is None:
        return RedirectResponse('/login', 303)
    if role and controller.system.session.user.role != role:
        return RedirectResponse('/', 303)
    return page_response(controller, route, request, request.query_params.get('message', ''))


def register_pages(prefix, role, pages):
    def handler_for(route):
        async def handler(request: Request):
            return await page_route(request, route, role)
        return handler

    for route in pages:
        router.add_api_route(f'/{prefix}/{route}', handler_for(route), methods=['GET'],
                             name=f'{prefix}_{route}', response_class=HTMLResponse)


register_pages('resident', Role.RESIDENT, ('dashboard', 'settings', 'appliances', 'analytics', 'tariffs', 'payments'))
register_pages('admin', Role.ADMINISTRATOR, ('requests', 'tariff_admin', 'statistics', 'analytics'))


@router.post('/resident/payments')
async def record_payment(request: Request):
    controller = session_for(request)
    if controller is None:
        return RedirectResponse('/login', 303)
    a = controller.system
    if a.session.user.role != Role.RESIDENT:
        raise HTTPException(403)
    form = await read_form(request)
    try:
        try:
            paid_on = date.fromisoformat(val(form, 'paidOn'))
        except ValueError:
            raise DomainError('Укажите корректную дату платежа.', ('paidOn',)) from None
        a.energy.recordPayment(val(form, 'amount'), paid_on)
        return redirect_notice('/resident/payments', 'Платеж записан')
    except DomainError as error:
        return page_response(controller, 'payments', request, form=form, error=error)


@router.get('/admin/appliances')
@router.get('/admin/appliances/new')
@router.get('/admin/appliances/{item_id:int}/edit')
async def appliance_catalog(request: Request):
    return await page_route(request, 'catalog')


@router.post('/admin/appliances/{key}')
async def save_catalog_item(request: Request, key: str):
    controller = session_for(request)
    if controller is None:
        return RedirectResponse('/login', 303)
    a = controller.system
    if key != 'new' and not key.isdecimal():
        raise HTTPException(404)
    form = await read_form(request)
    try:
        a.appliance.saveCatalogItem(0 if key == 'new' else int(key), val(form, 'name'), val(form, 'power'))
        return redirect_notice('/admin/appliances', 'Справочник обновлен')
    except DomainError as error:
        return page_response(controller, 'catalog', request, dialog='catalog', form=form, error=error)


@router.post('/admin/appliances/{item_id:int}/delete')
async def delete_catalog_item(request: Request, item_id: int):
    controller = session_for(request)
    if controller is None:
        return RedirectResponse('/login', 303)
    a = controller.system
    try:
        a.appliance.removeCatalogItem(item_id)
        return redirect_notice('/admin/appliances', 'Прибор удален из справочника')
    except DomainError as error:
        return redirect_notice('/admin/appliances', str(error), True)


@router.get('/resident/reading/new', response_class=HTMLResponse)
async def reading_new(request: Request):
    return await page_route(request, 'dashboard')


@router.post('/resident/reading')
async def reading_save(request: Request):
    controller = session_for(request)
    if controller is None:
        return RedirectResponse('/login', 303)
    f=await read_form(request)
    try:
        controller.handleInputReading(val(f, 'meterId'), val(f, 'dayValue'), val(f, 'nightValue', '0'))
        return redirect_notice('/resident/dashboard', 'Показания сохранены')
    except DomainError as error:
        return page_response(controller, 'dashboard', request, dialog='reading', form=f, error=error)

@router.post('/resident/meters')
async def meter_add(request: Request):
    controller = session_for(request)
    if controller is None:
        return RedirectResponse('/login', 303)
    a = controller.system
    f=await read_form(request)
    try:
        a.energy.addMeter(val(f, 'serialNumber'), EnergyType(val(f, 'energyType')))
        return redirect_notice('/resident/settings', 'Счетчик добавлен')
    except ValueError as error:
        return redirect_notice('/resident/settings', str(error) if isinstance(error, DomainError) else 'Выберите ресурс.', True)

@router.post('/resident/limits')
async def limit_save(request: Request):
    controller = session_for(request)
    if controller is None:
        return RedirectResponse('/login', 303)
    a = controller.system
    f=await read_form(request)
    try:
        a.energy.setLimit(EnergyType(val(f, 'energyType')), val(f, 'value'))
        return redirect_notice('/resident/settings', 'Лимит сохранен')
    except ValueError as error:
        return redirect_notice('/resident/settings', str(error) if isinstance(error, DomainError) else 'Выберите ресурс.', True)

@router.get('/resident/appliances/new', response_class=HTMLResponse)
async def appliance_new(request: Request):
    return await page_route(request, 'appliances')


@router.post('/resident/appliances')
async def appliance_add(request: Request):
    controller = session_for(request)
    if controller is None:
        return RedirectResponse('/login', 303)
    f=await read_form(request)
    try:
        controller.handleAddAppliance(val(f, 'name'), val(f, 'power'))
        return redirect_notice('/resident/appliances', 'Прибор добавлен')
    except DomainError as error:
        return page_response(controller, 'appliances', request, dialog='appliance', form=f, error=error)


@router.post('/resident/appliances/{item_id}/delete')
async def appliance_delete(request: Request, item_id: int):
    controller = session_for(request)
    if controller is None:
        return RedirectResponse('/login', 303)
    a = controller.system
    try:
        a.appliance.removeAppliance(item_id)
        return redirect_notice('/resident/appliances', 'Прибор удален')
    except DomainError as error:
        return redirect_notice('/resident/appliances', str(error), True)

@router.get('/resident/tariffs/{tariff_id}/confirm', response_class=HTMLResponse)
async def tariff_confirm(request: Request, tariff_id: int):
    return await page_route(request, 'tariffs')


@router.post('/resident/tariffs/{tariff_id}/request')
async def tariff_request(request: Request, tariff_id: int):
    controller = session_for(request)
    if controller is None:
        return RedirectResponse('/login', 303)
    a = controller.system
    tariff = a.tariffs.findById(tariff_id)
    resource = tariff.energyType.value if tariff else EnergyType.ELECTRICITY.value
    path = f'/resident/tariffs?resource={resource}'
    try:
        a.tariff.requestChange(tariff_id)
        return redirect_notice(path, 'Заявка отправлена')
    except DomainError as error:
        return redirect_notice(path, str(error), True)

@router.get('/admin/tariffs/new', response_class=HTMLResponse)
async def tariff_new(request: Request):
    return await page_route(request, 'tariff_admin')


@router.get('/admin/tariffs/{tariff_id}/edit', response_class=HTMLResponse)
async def tariff_edit(request: Request, tariff_id: int):
    return await page_route(request, 'tariff_admin')


@router.post('/admin/tariffs/{key}')
async def tariff_save(request: Request, key: str):
    controller = session_for(request)
    if controller is None:
        return RedirectResponse('/login', 303)
    f=await read_form(request)
    if key != 'new' and not key.isdecimal():
        raise HTTPException(404)
    try:
        tariff = controller.handleTariffEdit(key, val(f, 'name'), val(f, 'energyType'),
                                            val(f, 'dayRate'), val(f, 'nightRate'), val(f, 'active', '1') == '1')
        return redirect_notice(f'/admin/tariff_admin?resource={tariff.energyType.value}', 'Тариф сохранен')
    except DomainError as error:
        return page_response(controller, 'tariff_admin', request, dialog='tariff', form=f, error=error)


@router.post('/admin/requests/{request_id}/{decision}')
async def decide(request: Request, request_id: int, decision: str):
    controller = session_for(request)
    if controller is None:
        return RedirectResponse('/login', 303)
    if decision not in ('approve', 'reject'):
        raise HTTPException(404)
    try:
        controller.tariffUseCase.decideRequest(request_id, decision == 'approve')
        return redirect_notice('/admin/requests', 'Заявка одобрена' if decision == 'approve' else 'Заявка отклонена')
    except DomainError as error:
        return redirect_notice('/admin/requests', str(error), True)


EXPORT_TYPES = {
    'pdf': 'application/pdf',
    'xlsx': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    'csv': 'text/csv',
}


@router.get('/admin/analytics/export')
@router.get('/resident/analytics/export')
async def export(request: Request):
    controller = session_for(request)
    if controller is None:
        return RedirectResponse('/login', 303)
    a = controller.system
    admin = request.url.path.startswith('/admin/')
    if admin != (a.session.user.role == Role.ADMINISTRATOR):
        raise HTTPException(403)
    q = request.query_params
    try:
        suffix = q.get('format', 'pdf')
        if suffix not in EXPORT_TYPES:
            raise DomainError('Выберите PDF, Excel или CSV.')
        start, end, _, _, reports = controller.report_data(q)
    except (ValueError, OverflowError) as error:
        message = str(error) if isinstance(error, DomainError) else 'Выберите корректный период.'
        return HTMLResponse(shell('Ошибка', notice_html(message, 'error'), user=a.session.user), status_code=400)
    with NamedTemporaryFile(delete=False, suffix='.'+suffix) as tmp:
        path = Path(tmp.name)
    try:
        controller.handleExportReport(path, reports, start, end)
    except Exception:
        path.unlink(missing_ok=True)
        raise
    return FileResponse(path, filename=f'energy-report.{suffix}', media_type=EXPORT_TYPES[suffix],
                        background=BackgroundTask(path.unlink, missing_ok=True))


app = create_app()
