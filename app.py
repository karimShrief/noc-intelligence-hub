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
import ssl
import zipfile
import sys
from urllib.parse import urlsplit
ROOT=Path(__file__).resolve().parent
sys.path[:0]=[str(ROOT),str(ROOT/'vendor'),str(ROOT/'excel_reader.zip')]
from cmdb import security,repository,monitoring
from cmdb.preflight import validate
from cmdb.platform import Platform

def config(path):
    c=json.loads(path.read_text('utf-8-sig'))
    url=urlsplit(c['origin'])
    if not url.hostname or url.username or url.password or url.path not in ('','/') or url.query or url.fragment:
        raise ValueError('Set origin to the exact externally visible scheme, hostname and port.')
    addr=ipaddress.ip_address(c['bind'])
    local_http = url.scheme=='http' and addr.is_loopback and url.hostname in ('localhost','127.0.0.1','::1')
    cert, key = c.get('tls_cert'), c.get('tls_key')
    if bool(cert) != bool(key):
        raise ValueError('Supply both tls_cert and tls_key.')
    if c.get('internal_http') is True:
        private_ranges = ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16')
        if (cert or not any(addr in ipaddress.ip_network(net) for net in private_ranges)
                or url.scheme != 'http' or url.hostname != str(addr) or (url.port or 80) != int(c['port'])):
            raise ValueError('Internal HTTP requires a matching private IPv4 address and port.')
    elif cert:
        if url.scheme != 'https' or url.hostname != str(addr) or (url.port or 443) != int(c['port']):
            raise ValueError('The HTTPS origin must match the TLS listener IP and port.')
        for field in ('tls_cert', 'tls_key'):
            file = (path.parent / c[field]).resolve(strict=True)
            if file.is_relative_to(ROOT / 'web'):
                raise ValueError('Keep TLS credentials outside the web directory.')
            c[field] = str(file)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(c['tls_cert'], c['tls_key'], password=lambda: '')
    elif not addr.is_loopback or (url.scheme != 'https' and not local_http):
        raise ValueError('Select -InternalHttp for private LAN HTTP or supply an HTTPS certificate and key.')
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
    console = cmd.add_parser('operator-console', help='Open an optional host-only management listener')
    console.add_argument('--port', type=int, default=8766)
    inspect = cmd.add_parser('inspect-source', help='List monitoring worksheet headers and mapping fields')
    inspect.add_argument('workbook', type=Path)
    preview = cmd.add_parser('preview-source', help='Validate a workbook and stage an unpublished snapshot')
    preview.add_argument('source', choices=('Inventory', 'Connectivity', 'Monitoring'))
    preview.add_argument('workbook', type=Path)
    preview.add_argument('--mapping', type=Path, help='Monitoring column mapping JSON')
    publish = cmd.add_parser('publish-source', help='Publish a validated preview by ID')
    publish.add_argument('preview_id')
    reset=cmd.add_parser('reset-account');reset.add_argument('role',choices=['admin','agent'])
    migrate=cmd.add_parser('migrate-v1');migrate.add_argument('source',type=Path)
    recover=cmd.add_parser('recover');recover.add_argument('backup_id',nargs='?')
    args=parser.parse_args();cfg,root=config(args.config.resolve())
    if args.cmd=='check-config':
        print('Configuration valid.');return
    security.initialize(root)
    if args.cmd == 'inspect-source':
        validate(args.workbook)
        print(json.dumps({'sheets': monitoring.inspect(args.workbook), 'fields': monitoring.FIELDS}, indent=2))
        return
    if args.cmd in ('preview-source', 'publish-source'):
        actor = 'Local operator: ' + getpass.getuser()
        if args.cmd == 'preview-source':
            if args.mapping and args.source != 'Monitoring':
                raise ValueError('--mapping applies only to Monitoring.')
            mapping = json.loads(args.mapping.read_text('utf-8-sig')) if args.mapping else None
            result = repository.preview(root, args.source, args.workbook.name, args.workbook, mapping, actor)
        else:
            result = repository.apply(root, args.preview_id, actor)
        print(json.dumps(result, indent=2))
        return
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
    operator = args.cmd == 'operator-console'
    if operator:
        if not 1 <= args.port <= 65535:
            raise ValueError('Invalid operator console port.')
        cfg.update(bind='127.0.0.1', port=args.port, origin=f'http://127.0.0.1:{args.port}', tls_cert=None, tls_key=None)
    print('NOC Intelligence Hub V2.0 | '+cfg['origin'],flush=True)
    uvicorn.run(Platform(root,cfg['origin'],cfg['session_hours'],operator=operator),host=cfg['bind'],port=cfg['port'],workers=1,
        ssl_certfile=cfg.get('tls_cert'),ssl_keyfile=cfg.get('tls_key'),
        interface='asgi3',loop='asyncio',http='h11',ws='none',lifespan='off',access_log=False,proxy_headers=False,
        log_config=None,server_header=False,limit_concurrency=48,timeout_keep_alive=5)

if __name__=='__main__':
    try:main()
    except (ValueError,OSError,sqlite3.Error,security.Denied,zipfile.BadZipFile) as e:print('Startup error:',e,file=sys.stderr);sys.exit(1)
