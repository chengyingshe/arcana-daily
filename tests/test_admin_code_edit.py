"""Admin code edits use isolated PostgreSQL; never rewrite prior credits."""
import os
import uuid
import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from app.database import Base, get_db
from app.dependencies import get_current_admin
from app.models import User, RedeemCode
from app.routers.admin import router

@pytest.mark.asyncio
@pytest.mark.skipif(not os.getenv('ANALYTICS_TEST_DATABASE_URL'), reason='requires disposable PostgreSQL')
async def test_code_edit_validation_and_used_record_guards():
    engine=create_async_engine(os.environ['ANALYTICS_TEST_DATABASE_URL'])
    sessions=async_sessionmaker(engine,expire_on_commit=False)
    async with engine.begin() as conn: await conn.run_sync(Base.metadata.create_all)
    admin=User(id=uuid.uuid4(),email=f'{uuid.uuid4()}@example.invalid',name='Fixture admin',role='admin')
    code=RedeemCode(id=uuid.uuid4(),code=str(uuid.uuid4()),credits=10,max_uses=5,used_count=0,created_by=admin.id)
    async with sessions.begin() as db: db.add(admin);await db.flush();db.add(code)
    app=FastAPI();app.include_router(router,prefix='/api/v1')
    async def database():
        async with sessions.begin() as db: yield db
    app.dependency_overrides[get_db]=database
    app.dependency_overrides[get_current_admin]=lambda:admin
    path='/api/v1/admin/codes/'+str(code.id)
    async with AsyncClient(transport=ASGITransport(app=app),base_url='http://isolated') as client:
        response=await client.put(path,json={'credits':25,'max_uses':8});assert response.status_code==200
        assert response.json()['credits']==25 and response.json()['max_uses']==8
        for body in [{'credits':0,'max_uses':2},{'credits':25,'max_uses':0},{'credits':1000001,'max_uses':2}]:
            assert (await client.put(path,json=body)).status_code==422
        assert (await client.put('/api/v1/admin/codes/'+str(uuid.uuid4()),json={'credits':1,'max_uses':1})).status_code==404
        async with sessions.begin() as db:
            saved=await db.get(RedeemCode,code.id);saved.used_count=3
        assert (await client.put(path,json={'credits':26,'max_uses':8})).status_code==409
        assert (await client.put(path,json={'credits':25,'max_uses':2})).status_code==409
        assert (await client.put(path,json={'credits':25,'max_uses':10})).status_code==200
        async with sessions() as db:
            saved=await db.get(RedeemCode,code.id)
            assert saved.credits==25 and saved.used_count==3 and saved.max_uses==10
    await engine.dispose()
