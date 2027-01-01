from pathlib import Path
import subprocess,tempfile,os,csv,sqlite3,zipfile,xml.etree.ElementTree as ET
ROOT=Path.cwd()
APP=ROOT/'bin/Debug/net10.0/SoloPractice.dll'
NS={'s':'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
def edit(path, sheet, updates):
    with zipfile.ZipFile(path) as z:
        contents={name:z.read(name) for name in z.namelist()}
    key=f'xl/worksheets/sheet{sheet}.xml'
    root=ET.fromstring(contents[key])
    for address,value in updates.items():
        cell=root.find(f".//s:c[@r='{address}']",NS)
        if cell is None:
            if value is None: continue
            raise AssertionError(f'missing cell {address}')
        for child in list(cell): cell.remove(child)
        cell.attrib.pop('t',None)
        if value is not None:
            ET.SubElement(cell,'{'+NS['s']+'}v').text=str(value)
    contents[key]=ET.tostring(root,encoding='utf-8',xml_declaration=True)
    with zipfile.ZipFile(path,'w',zipfile.ZIP_DEFLATED) as z:
        for name,data in contents.items(): z.writestr(name,data)
with tempfile.TemporaryDirectory(prefix='solopractice-regression-') as tmp:
    d=Path(tmp)
    env={**os.environ,'SOLOPRACTICE_DATA_DIRECTORY':str(d/'data')}
    def run(*args, success=True):
        result=subprocess.run(['dotnet',str(APP),*map(str,args)],env=env,text=True,capture_output=True)
        print(result.stdout.strip() or result.stderr.strip())
        if success: assert result.returncode==0,result.stderr
        else: assert result.returncode!=0, result.stdout
    def csvfile(date,rows):
        f=d/f'Chase8936_Activity_{date}.csv'
        with f.open('w',newline='') as stream:
            w=csv.writer(stream);w.writerow(['Details','Posting Date','Description','Amount','Type','Balance','Check or Slip #']);w.writerows(rows)
        return f
    def short(ind): return f'ORIG CO NAME:TEST INSURANCE CO ENTRY DESCR:PAYMENT SEC:CCD IND ID:{ind} ORIG ID:1234567890'
    def full(ind,trace,ref):return f'ORIG CO NAME:TEST INSURANCE ORIG ID:1234567890 DESC DATE:261130 CO ENTRY DESCR:PAYMENT SEC:CCD TRACE#:{trace} EED:261130 IND ID:{ind} IND NAME:TEST TRN:{ref}'
    p=csvfile('20261130',[
        ['CREDIT','11/30/2026',short('CLIENT1'),'100.00','ACH_CREDIT','',''],
        ['DEBIT','11/30/2026','CHECK 1410','-405.00','CHECK_PAID','',''],
        ['CREDIT','11/30/2026',short('CLIENT2'),'50.00','ACH_CREDIT','',''],
        ['CREDIT','11/30/2026',short('CLIENT3'),'50.00','ACH_CREDIT','',''],
    ])
    q=csvfile('20261201',[
        ['CREDIT','11/30/2026',full('CLIENT1','123456780000001','REF1'),'100.00','ACH_CREDIT','1200.00',''],
        ['DEBIT','11/30/2026','CHECK 1410','-405.00','CHECK_PAID','1000.00','1410'],
        ['CREDIT','11/30/2026',full('CLIENT2','123456780000002','REF2'),'50.00','ACH_CREDIT','1050.00',''],
        ['CREDIT','11/30/2026',full('CLIENT3','123456780000003','REF3'),'50.00','ACH_CREDIT','1100.00',''],
        ['CREDIT','11/30/2026',full('CLIENT4','123456780000004','REF4'),'50.00','ACH_CREDIT','1150.00',''],
    ])
    run('--import-chase',p)
    db=d/'data'/'SoloPractice.db'
    def query(sql):
        with sqlite3.connect(db) as c: return c.execute(sql).fetchall()
    assert query('select count(*) from Transactions')==[(4,)]
    # Simulate a pre-fix pending check: the old importer left its check number
    # null and stored the raw bank description, even when the number was present.
    with sqlite3.connect(db) as c:
        check_id=c.execute("select Id from Transactions where AmountCents=-40500").fetchone()[0]
        c.execute("update DepositTransactions set CheckOrSlipNumber=NULL where TransactionId=?", (check_id,))
        c.execute("insert into UnparsedDepositDescriptions values (?,?)", (check_id,'CHECK   1410'))
    run('--import-chase',q)
    assert query('select count(*) from Transactions')==[(5,)],query('select count(*) from Transactions')
    assert query('select count(*) from AchTransactionsExpanded where TraceNumber is not null')==[(4,)]
    run('--import-chase',q)
    assert query('select count(*) from Transactions')==[(5,)]
    wb=d/'test.xlsx'
    run('--accounting-update',2026,wb)
    # Find account sheet indices from known generated sheet ordering.
    # Clear one complete activity row while retaining A, E, H and I;
    # also edit credit-card opening balance.
    edit(wb,2,{'B4':None,'C4':None,'D4':None,'F4':None,'G4':None})
    edit(wb,4,{'E3':-37.10})
    run('--accounting-sync',2026,wb)
    assert query('select count(*) from AccountingEntries where IsSuppressed=1')==[(1,)]
    assert query('select m.Cents from AccountingEntries e join Accounts a on a.Id=e.AccountId join AccountingMoneyValues m on m.Id=e.AmountId where a.Last4="8027" and IsOpeningBalance=1')==[(-3710,)]
    old=query('select count(*) from AccountingEntryTransactions')
    run('--accounting-update',2026,wb)
    assert query('select count(*) from AccountingEntryTransactions')==old
    assert query('select count(*) from AccountingEntries where IsSuppressed=1')==[(1,)]
    assert query('select m.Cents from AccountingEntries e join Accounts a on a.Id=e.AccountId join AccountingMoneyValues m on m.Id=e.AmountId where a.Last4="8027" and IsOpeningBalance=1')==[(-3710,)]
    # A partial edit remains invalid, with no ledger change.
    edit(wb,2,{'D4':None})
    run('--accounting-sync',2026,wb,success=False)
    assert query('select count(*) from AccountingEntries where IsSuppressed=1')==[(1,)]
    assert query('pragma integrity_check')==[('ok',)]
    assert query('pragma foreign_key_check')==[]
print('All accounting regression checks passed.')
