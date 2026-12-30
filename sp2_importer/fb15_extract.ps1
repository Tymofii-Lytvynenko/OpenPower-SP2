param(
    [Parameter(Mandatory=$true)][string]$FbClientDir,
    [Parameter(Mandatory=$true)][string]$DatabaseCopyPath,
    [Parameter(Mandatory=$true)][string]$OutputDir
)

$ErrorActionPreference = "Stop"
$env:PATH = "$FbClientDir;$env:PATH"
$env:FIREBIRD = $FbClientDir

$csCode = @'
using System;
using System.Collections.Generic;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;

public static class Fb15Extractor
{
    private const int SQL_VARYING = 448;
    private const int SQL_TEXT = 452;
    private const int SQL_DOUBLE = 480;
    private const int SQL_FLOAT = 482;
    private const int SQL_LONG = 496;
    private const int SQL_SHORT = 500;
    private const int SQL_TIMESTAMP = 510;
    private const int SQL_BLOB = 520;
    private const int SQL_TYPE_TIME = 560;
    private const int SQL_TYPE_DATE = 570;
    private const int SQL_INT64 = 580;

    [DllImport("fbclient.dll", CallingConvention = CallingConvention.StdCall)]
    private static extern int isc_attach_database(
        [Out] int[] status,
        short dbNameLen,
        [MarshalAs(UnmanagedType.LPStr)] string dbName,
        ref IntPtr dbHandle,
        short dpbLen,
        byte[] dpb);

    [DllImport("fbclient.dll", CallingConvention = CallingConvention.StdCall)]
    private static extern int isc_detach_database([Out] int[] status, ref IntPtr dbHandle);

    [DllImport("fbclient.dll", CallingConvention = CallingConvention.StdCall)]
    private static extern int isc_start_transaction(
        [Out] int[] status,
        ref IntPtr trHandle,
        short dbCount,
        ref IntPtr dbHandle,
        short tpbLen,
        byte[] tpb);

    [DllImport("fbclient.dll", CallingConvention = CallingConvention.StdCall)]
    private static extern int isc_commit_transaction([Out] int[] status, ref IntPtr trHandle);

    [DllImport("fbclient.dll", CallingConvention = CallingConvention.StdCall)]
    private static extern int isc_dsql_allocate_statement([Out] int[] status, ref IntPtr dbHandle, ref IntPtr stmtHandle);

    [DllImport("fbclient.dll", CallingConvention = CallingConvention.StdCall)]
    private static extern int isc_dsql_free_statement([Out] int[] status, ref IntPtr stmtHandle, ushort option);

    [DllImport("fbclient.dll", CallingConvention = CallingConvention.StdCall)]
    private static extern int isc_dsql_prepare(
        [Out] int[] status,
        ref IntPtr trHandle,
        ref IntPtr stmtHandle,
        ushort length,
        [MarshalAs(UnmanagedType.LPStr)] string statement,
        ushort dialect,
        IntPtr xsqlda);

    [DllImport("fbclient.dll", CallingConvention = CallingConvention.StdCall)]
    private static extern int isc_dsql_describe([Out] int[] status, ref IntPtr stmtHandle, ushort dialect, IntPtr xsqlda);

    [DllImport("fbclient.dll", CallingConvention = CallingConvention.StdCall)]
    private static extern int isc_dsql_execute([Out] int[] status, ref IntPtr trHandle, ref IntPtr stmtHandle, ushort dialect, IntPtr inSqlda);

    [DllImport("fbclient.dll", CallingConvention = CallingConvention.StdCall)]
    private static extern int isc_dsql_fetch([Out] int[] status, ref IntPtr stmtHandle, ushort dialect, IntPtr outSqlda);

    private static void Check(int[] status, string op)
    {
        if (status[0] == 1 && status[1] != 0)
        {
            throw new InvalidOperationException("Firebird error during " + op + ": code=" + status[1]);
        }
    }

    private static IntPtr AllocSqlda(short sqln)
    {
        // XSQLDA header: 24 bytes (short version, char[8] sqldaid, int sqldabc, short sqln, short sqld)
        // Wait: 2 + 8 + 2(pad) + 4 + 2 + 2 = 20 bytes!
        // XSQLVAR: 152 bytes on 32-bit Windows
        int size = 20 + sqln * 152;
        IntPtr ptr = Marshal.AllocHGlobal(size);
        for (int i = 0; i < size; i++) Marshal.WriteByte(ptr, i, 0);
        Marshal.WriteInt16(ptr, 0, 1); // SQLDA_VERSION1
        Marshal.WriteInt16(ptr, 16, sqln);
        return ptr;
    }

    public static List<string[]> Query(IntPtr db, IntPtr tr, string sql)
    {
        int[] status = new int[20];
        IntPtr stmt = IntPtr.Zero;
        isc_dsql_allocate_statement(status, ref db, ref stmt);
        Check(status, "allocate_statement");

        IntPtr sqlda = AllocSqlda(1);
        var buffers = new List<IntPtr>();
        var indBuffers = new List<IntPtr>();
        try
        {
            isc_dsql_prepare(status, ref tr, ref stmt, 0, sql, 3, sqlda);
            Check(status, "prepare: " + sql);

            short sqld = Marshal.ReadInt16(sqlda, 18);
            if (sqld > 1)
            {
                Marshal.FreeHGlobal(sqlda);
                sqlda = AllocSqlda(sqld);
                isc_dsql_describe(status, ref stmt, 3, sqlda);
                Check(status, "describe: " + sql);
            }

            var colNames = new string[sqld];
            var colTypes = new int[sqld];
            var colLens = new short[sqld];
            var colScales = new short[sqld];

            for (int i = 0; i < sqld; i++)
            {
                int varOff = 20 + i * 152;
                short sqltype = Marshal.ReadInt16(sqlda, varOff + 0);
                short sqlscale = Marshal.ReadInt16(sqlda, varOff + 2);
                short sqllen = Marshal.ReadInt16(sqlda, varOff + 6);
                int baseType = sqltype & ~1;
                colTypes[i] = baseType;
                colLens[i] = sqllen;
                colScales[i] = sqlscale;

                int allocLen = (baseType == SQL_VARYING) ? (sqllen + 2) : Math.Max((int)sqllen, 8);
                IntPtr dataBuf = Marshal.AllocHGlobal(allocLen);
                IntPtr indBuf = Marshal.AllocHGlobal(2);
                Marshal.WriteInt16(indBuf, 0);
                buffers.Add(dataBuf);
                indBuffers.Add(indBuf);

                Marshal.WriteIntPtr(sqlda, varOff + 8, dataBuf);
                Marshal.WriteIntPtr(sqlda, varOff + 12, indBuf);

                short aliasLen = Marshal.ReadInt16(sqlda, varOff + 118);
                byte[] nameBytes = new byte[Math.Min((int)aliasLen, 32)];
                Marshal.Copy(IntPtr.Add(sqlda, varOff + 120), nameBytes, 0, nameBytes.Length);
                colNames[i] = Encoding.ASCII.GetString(nameBytes).Trim();
            }

            isc_dsql_execute(status, ref tr, ref stmt, 3, IntPtr.Zero);
            Check(status, "execute: " + sql);

            var rows = new List<string[]>();
            rows.Add(colNames);

            while (true)
            {
                int fetchRes = isc_dsql_fetch(status, ref stmt, 3, sqlda);
                if (fetchRes == 100) break;
                if (fetchRes != 0) Check(status, "fetch: " + sql);

                var row = new string[sqld];
                for (int i = 0; i < sqld; i++)
                {
                    short ind = Marshal.ReadInt16(indBuffers[i]);
                    if (ind < 0) { row[i] = ""; continue; }
                    int t = colTypes[i];
                    IntPtr b = buffers[i];
                    if (t == SQL_TEXT)
                    {
                        byte[] raw = new byte[colLens[i]];
                        Marshal.Copy(b, raw, 0, raw.Length);
                        row[i] = Encoding.GetEncoding(1252).GetString(raw).TrimEnd();
                    }
                    else if (t == SQL_VARYING)
                    {
                        short vlen = Marshal.ReadInt16(b, 0);
                        byte[] raw = new byte[Math.Max(0, Math.Min((int)vlen, (int)colLens[i]))];
                        Marshal.Copy(IntPtr.Add(b, 2), raw, 0, raw.Length);
                        row[i] = Encoding.GetEncoding(1252).GetString(raw);
                    }
                    else if (t == SQL_SHORT)
                    {
                        row[i] = Marshal.ReadInt16(b).ToString();
                    }
                    else if (t == SQL_LONG)
                    {
                        row[i] = Marshal.ReadInt32(b).ToString();
                    }
                    else if (t == SQL_INT64)
                    {
                        long v = Marshal.ReadInt64(b);
                        if (colScales[i] < 0)
                            row[i] = (v * Math.Pow(10.0, colScales[i])).ToString(System.Globalization.CultureInfo.InvariantCulture);
                        else
                            row[i] = v.ToString();
                    }
                    else if (t == SQL_FLOAT)
                    {
                        byte[] raw = new byte[4];
                        Marshal.Copy(b, raw, 0, 4);
                        row[i] = BitConverter.ToSingle(raw, 0).ToString(System.Globalization.CultureInfo.InvariantCulture);
                    }
                    else if (t == SQL_DOUBLE)
                    {
                        byte[] raw = new byte[8];
                        Marshal.Copy(b, raw, 0, 8);
                        row[i] = BitConverter.ToDouble(raw, 0).ToString(System.Globalization.CultureInfo.InvariantCulture);
                    }
                    else
                    {
                        row[i] = "";
                    }
                }
                rows.Add(row);
            }
            return rows;
        }
        finally
        {
            foreach (var p in buffers) Marshal.FreeHGlobal(p);
            foreach (var p in indBuffers) Marshal.FreeHGlobal(p);
            Marshal.FreeHGlobal(sqlda);
            isc_dsql_free_statement(status, ref stmt, 2); // DSQL_drop
        }
    }

    public static void ExtractAll(string dbPath, string outDir)
    {
        Directory.CreateDirectory(outDir);
        int[] status = new int[20];
        IntPtr db = IntPtr.Zero;
        // DPB: isc_dpb_version1 (1), isc_dpb_user_name (28), "SYSDBA", isc_dpb_password (29), "masterkey"
        var dpbList = new List<byte> { 1, 28, 6 };
        dpbList.AddRange(Encoding.ASCII.GetBytes("SYSDBA"));
        dpbList.Add(29); dpbList.Add(9);
        dpbList.AddRange(Encoding.ASCII.GetBytes("masterkey"));
        byte[] dpb = dpbList.ToArray();

        isc_attach_database(status, (short)dbPath.Length, dbPath, ref db, (short)dpb.Length, dpb);
        Check(status, "attach_database");

        IntPtr tr = IntPtr.Zero;
        try
        {
            byte[] tpb = new byte[] { 3, 8, 9 }; // isc_tpb_version3, isc_tpb_read, isc_tpb_read_committed
            isc_start_transaction(status, ref tr, 1, ref db, (short)tpb.Length, tpb);
            Check(status, "start_transaction");

            var relRows = Query(db, tr, "SELECT RDB$RELATION_NAME FROM RDB$RELATIONS WHERE (RDB$SYSTEM_FLAG IS NULL OR RDB$SYSTEM_FLAG = 0) AND RDB$VIEW_BLR IS NULL ORDER BY RDB$RELATION_NAME");
            var tables = new List<string>();
            for (int r = 1; r < relRows.Count; r++)
            {
                string tbl = relRows[r][0].Trim();
                if (!string.IsNullOrEmpty(tbl)) tables.Add(tbl);
            }

            var utf8NoBom = new UTF8Encoding(false);
            File.WriteAllLines(Path.Combine(outDir, "_tables.txt"), tables, utf8NoBom);

            foreach (string tbl in tables)
            {
                try
                {
                    var data = Query(db, tr, "SELECT * FROM \"" + tbl + "\"");
                    using (var sw = new StreamWriter(Path.Combine(outDir, tbl + ".tsv"), false, utf8NoBom))
                    {
                        foreach (var row in data)
                        {
                            for (int c = 0; c < row.Length; c++)
                            {
                                if (c > 0) sw.Write('\t');
                                sw.Write((row[c] ?? "").Replace('\t', ' ').Replace('\r', ' ').Replace('\n', ' '));
                            }
                            sw.WriteLine();
                        }
                    }
                }
                catch (Exception ex)
                {
                    File.AppendAllText(Path.Combine(outDir, "_errors.txt"), tbl + ": " + ex.Message + Environment.NewLine);
                }
            }
            isc_commit_transaction(status, ref tr);
        }
        finally
        {
            isc_detach_database(status, ref db);
        }
    }
}
'@

Add-Type -TypeDefinition $csCode -Language CSharp
[Fb15Extractor]::ExtractAll($DatabaseCopyPath, $OutputDir)
Write-Output "EXTRACTION_COMPLETE"
