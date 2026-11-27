"""Centralized NOC Intelligence Hub server and local administrative console."""
import argparse
import getpass
import ipaddress
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import sqlite3
import sys
from urllib.parse import urlsplit
ROOT=Path(__file__).resolve().parent
sys.path[:0]=[str(ROOT),str(ROOT/'vendor'),str(ROOT/'excel_reader.zip')]
from cmdb import security,repository
from cmdb.platform import Platform

def config(path):
    c=json.loads(path.read_text('utf-8-sig'))
    url=urlsplit(c['origin'])
    if not url.hostname or url.username or url.password or url.path not in ('','/') or url.query or url.fragment:
        raise ValueError('Set origin to the exact externally visible scheme, hostname and port.')
    addr=ipaddress.ip_address(c['bind'])
    local_http = url.scheme=='http' and addr.is_loopback and url.hostname in ('localhost','127.0.0.1','::1')
    if c.get('internal_http') is True:
        try:
            target=ipaddress.IPv4Address(url.hostname)
        except ValueError as exc:
            raise ValueError('Direct LAN mode needs the private IPv4 browser address.') from exc
        internal=any(target in ipaddress.ip_network(block) for block in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16'))
        if not internal or url.scheme!='http' or (url.port or 80)!=int(c['port']) or str(addr) not in ('0.0.0.0',str(target)):
            raise ValueError('Direct LAN mode requires a private IPv4 HTTP origin matching the listening port and a wildcard or matching bind address.')
    else:
        if not (addr.is_loopback or addr.is_private and not addr.is_unspecified and not addr.is_link_local):
            raise ValueError('Wildcard binding requires explicit direct LAN configuration.')
        if url.scheme!='https' and not local_http:
            raise ValueError('Use an HTTPS origin or enable internal_http for the direct LAN listener.')
    if not 1<=int(c['port'])<=65535 or not 0.1<=float(c['session_hours'])<=24:raise ValueError('Invalid port or session duration.')
    root=(path.parent/c['data_dir']).resolve()
    if root==ROOT/'web' or ROOT/'web' in root.parents:raise ValueError('Use a private data directory outside web.')
    return c,root

def get_credentials(role):
    name=input(role+' username: ').strip()
    pwd=getpass.getpass(role+' password (14+ characters): ')
    if pwd!=getpass.getpass('Confirm password: '):raise ValueError('Passwords differ.')
    return name,pwd

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config',type=Path,default=ROOT/'server.json')
    cmd=parser.add_subparsers(dest='cmd',required=True)
    for name in ('setup','serve','initialize-accounts','check-config'):cmd.add_parser(name)
    reset=cmd.add_parser('reset-account');reset.add_argument('role',choices=['admin','agent'])
    migrate=cmd.add_parser('migrate-v1');migrate.add_argument('source',type=Path)
    recover=cmd.add_parser('recover');recover.add_argument('backup_id',nargs='?')
    args=parser.parse_args();cfg,root=config(args.config.resolve())
    if args.cmd=='check-config':
        print('Configuration valid.');return
    security.initialize(root)
    if args.cmd=='recover':
        if not args.backup_id:
            with security.control(root) as db:
                for row in db.execute("SELECT id,created,source FROM generation WHERE status IN ('active','backup') ORDER BY rowid DESC"):
                    if (root/'backups'/row[0]).is_dir():print(*row)
            return
        print('Recovering backup',args.backup_id)
        if input('Type RECOVER to publish this backup: ')!='RECOVER':raise ValueError('Recovery cancelled.')
        repository.apply(root,args.backup_id,'Local recovery',True)
        print('Backup recovered.');return
    if args.cmd in ('setup','initialize-accounts'):
        with security.control(root) as db:
            roles=[r[0] for r in db.execute('SELECT role FROM account')]
            if args.cmd=='initialize-accounts' and sorted(roles)==['admin','agent']:
                print('Existing administrator and agent accounts detected.');return
            if roles:raise ValueError('Accounts already initialized. Use reset-account for recovery.')
            pairs=[(r,*get_credentials(r)) for r in ('admin','agent')]
            db.execute('BEGIN IMMEDIATE')
            if db.execute('SELECT count(*) FROM account').fetchone()[0]:raise ValueError('Already initialized.')
            for r,n,p in pairs:security.credentials(db,r,n,p,'Local setup')
        print('Two application accounts are ready.');return
    if args.cmd=='reset-account':
        n,p=get_credentials(args.role)
        with security.control(root) as db:
            if db.execute('SELECT count(*) FROM account').fetchone()[0]!=2:raise ValueError('Run setup first.')
            security.credentials(db,args.role,n,p,'Local recovery')
        print('Credentials updated. Previous sessions revoked.');return
    if args.cmd=='migrate-v1':
        repository.migrate(root,args.source.resolve(),'Local administrator')
        print('Migration completed. The V1 directory was preserved.');return
    with security.control(root) as db:
        if {r[0] for r in db.execute('SELECT role FROM account')}!={'admin','agent'}:raise ValueError('Run Setup-Accounts.bat first.')
    logger=logging.getLogger();logger.setLevel(logging.INFO)
    log=RotatingFileHandler(root/'server.log',maxBytes=2*1024**2,backupCount=4,encoding='utf8')
    log.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(name)s %(message)s'))
    logger.addHandler(log);logger.addHandler(logging.StreamHandler())
    import uvicorn
    print('NOC Intelligence Hub V2.0 | '+cfg['origin'],flush=True)
    uvicorn.run(Platform(root,cfg['origin'],cfg['session_hours']),host=cfg['bind'],port=cfg['port'],workers=1,
        interface='asgi3',loop='asyncio',http='h11',ws='none',lifespan='off',access_log=False,proxy_headers=False,
        log_config=None,server_header=False,limit_concurrency=48,timeout_keep_alive=5)

if __name__=='__main__':
    try:main()
    except (ValueError,OSError,sqlite3.Error) as e:print('Startup error:',e,file=sys.stderr);sys.exit(1)
