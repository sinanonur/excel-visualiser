import React, { useEffect, useState } from 'react';
import {
  Alert,
  Autocomplete,
  Box,
  Button,
  FormControl,
  InputLabel,
  LinearProgress,
  MenuItem,
  Select,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  TextField,
  Typography
} from '@mui/material';
import { Download } from '@mui/icons-material';
import axios from 'axios';
import API_BASE_URL from '../config';
import { blobErrorMessage, saveResponse } from '../download';

const CALCULATIONS = {
  count: 'Number of rows',
  sum: 'Sum',
  mean: 'Mean',
  median: 'Median',
  min: 'Minimum',
  max: 'Maximum',
};
const PERIODS = { day: 'Day', month: 'Month', quarter: 'Quarter', year: 'Year' };

const show = (value) => (value === null || value === undefined
  ? ''
  : value.toLocaleString(undefined, { maximumFractionDigits: 2 }));

const PivotTable = ({ data, columnInfo, refreshKey, onError }) => {
  const [rows, setRows] = useState([]);
  const [column, setColumn] = useState(null);
  const [calculation, setCalculation] = useState('count');
  const [value, setValue] = useState(null);
  const [period, setPeriod] = useState('month');
  const [pivot, setPivot] = useState(null);
  const [message, setMessage] = useState('');
  const [loading, setLoading] = useState(false);

  const typeOf = (name) => columnInfo[name]?.type;
  const groupColumns = data.columns.filter((name) => typeOf(name) !== 'empty');
  const numericColumns = data.columns.filter((name) => typeOf(name) === 'numeric');

  // Choices whose column vanished (new file, other sheet) are ignored.
  const validRows = rows.filter((name) => groupColumns.includes(name));
  const validColumn = groupColumns.includes(column) && !validRows.includes(column) ? column : null;
  const validValue = numericColumns.includes(value) ? value : null;
  const needsValue = calculation !== 'count';
  const hasDates = [...validRows, validColumn].some((name) => typeOf(name) === 'datetime');
  const ready = validRows.length > 0 && (!needsValue || validValue);

  const config = ready
    ? JSON.stringify({
      rows: validRows, column: validColumn, agg: calculation, value: needsValue ? validValue : null, period,
    })
    : null;

  useEffect(() => {
    if (!config) {
      setPivot(null);
      setMessage('');
      return undefined;
    }
    let cancelled = false;
    setLoading(true);
    axios.post(`${API_BASE_URL}/pivot`, JSON.parse(config))
      .then((response) => {
        if (cancelled) return;
        setPivot(response.data);
        setMessage('');
      })
      .catch((error) => {
        if (cancelled) return;
        setPivot(null);
        setMessage(error.response?.data?.error || `Cannot reach the backend at ${API_BASE_URL}`);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [config, refreshKey]);

  const download = async (format) => {
    try {
      const response = await axios.post(
        `${API_BASE_URL}/pivot/export`, { ...JSON.parse(config), format }, { responseType: 'blob' },
      );
      saveResponse(response, `pivot.${format}`);
    } catch (error) {
      onError(await blobErrorMessage(error, 'Export failed'));
    }
  };

  const totalLabel = pivot?.columns.length ? 'Total' : pivot?.title;

  return (
    <Box>
      <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 2, mb: 2 }}>
        <Autocomplete
          multiple
          size="small"
          options={groupColumns.filter((name) => name !== validColumn)}
          value={validRows}
          onChange={(event, chosen) => chosen.length <= 2 && setRows(chosen)}
          renderInput={(params) => <TextField {...params} label="Rows (one or two columns)" />}
          sx={{ minWidth: 300, flexGrow: 1 }}
        />
        <Autocomplete
          size="small"
          options={groupColumns.filter((name) => !validRows.includes(name))}
          value={validColumn}
          onChange={(event, chosen) => setColumn(chosen)}
          renderInput={(params) => <TextField {...params} label="Columns (optional)" />}
          sx={{ minWidth: 220 }}
        />
        <FormControl size="small" sx={{ minWidth: 170 }}>
          <InputLabel id="pivot-calculation-label">Show</InputLabel>
          <Select
            labelId="pivot-calculation-label"
            label="Show"
            value={calculation}
            onChange={(event) => setCalculation(event.target.value)}
          >
            {Object.entries(CALCULATIONS).map(([key, label]) => (
              <MenuItem key={key} value={key} disabled={key !== 'count' && numericColumns.length === 0}>{label}</MenuItem>
            ))}
          </Select>
        </FormControl>
        {needsValue && (
          <Autocomplete
            size="small"
            options={numericColumns}
            value={validValue}
            onChange={(event, chosen) => setValue(chosen)}
            renderInput={(params) => <TextField {...params} label="Of (number)" />}
            sx={{ minWidth: 200 }}
          />
        )}
        {hasDates && (
          <FormControl size="small" sx={{ minWidth: 130 }}>
            <InputLabel id="pivot-period-label">Dates by</InputLabel>
            <Select
              labelId="pivot-period-label"
              label="Dates by"
              value={period}
              onChange={(event) => setPeriod(event.target.value)}
            >
              {Object.entries(PERIODS).map(([key, label]) => (
                <MenuItem key={key} value={key}>{label}</MenuItem>
              ))}
            </Select>
          </FormControl>
        )}
      </Box>

      <Box sx={{ height: 4 }}>{loading && <LinearProgress />}</Box>
      {message && <Alert severity="info">{message}</Alert>}
      {!config && (
        <Typography color="text.secondary" sx={{ py: 3 }}>
          {validRows.length === 0
            ? 'Choose a column to group the rows by.'
            : 'Choose the number to calculate with.'}
        </Typography>
      )}

      {pivot && (
        <>
          <Box sx={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 1, mb: 1 }}>
            <Typography variant="subtitle1" sx={{ flexGrow: 1, fontWeight: 600 }}>
              {pivot.title} by {pivot.row_fields.join(' and ')}
              {pivot.column_field ? `, across ${pivot.column_field}` : ''}
              {data.has_filters ? ' (filtered rows)' : ''}
            </Typography>
            {['csv', 'xlsx'].map((format) => (
              <Button key={format} size="small" startIcon={<Download />} onClick={() => download(format)}>
                {format === 'csv' ? 'CSV' : 'Excel'}
              </Button>
            ))}
          </Box>
          <TableContainer sx={{ maxHeight: 600, border: 1, borderColor: 'divider', borderRadius: 1 }}>
            <Table stickyHeader size="small" data-testid="pivot-table" sx={{ width: 'auto', minWidth: '50%' }}>
              <TableHead>
                <TableRow>
                  {pivot.row_fields.map((name) => <TableCell key={name}>{name}</TableCell>)}
                  {pivot.columns.map((name) => <TableCell key={name} align="right">{name}</TableCell>)}
                  <TableCell align="right">{totalLabel}</TableCell>
                </TableRow>
              </TableHead>
              <TableBody sx={{ fontVariantNumeric: 'tabular-nums' }}>
                {pivot.rows.map((row, index) => {
                  const repeated = index > 0 && row.labels.length > 1 && pivot.rows[index - 1].labels[0] === row.labels[0];
                  return (
                    <TableRow key={row.labels.join('\u0000')} hover>
                      {row.labels.map((label, position) => (
                        <TableCell key={position} sx={position === 0 && repeated ? { color: 'text.disabled' } : undefined}>
                          {label}
                        </TableCell>
                      ))}
                      {row.values.map((cell, position) => (
                        <TableCell key={pivot.columns[position]} align="right">{show(cell)}</TableCell>
                      ))}
                      <TableCell align="right" sx={pivot.columns.length ? { fontWeight: 600 } : undefined}>
                        {show(row.total)}
                      </TableCell>
                    </TableRow>
                  );
                })}
                <TableRow sx={{ '& td': { fontWeight: 600, borderTop: 1, borderColor: 'divider' } }}>
                  <TableCell colSpan={pivot.row_fields.length}>
                    {pivot.title.startsWith('Rows') || pivot.title.startsWith('Sum') ? 'Total' : 'All rows'}
                  </TableCell>
                  {pivot.totals.map((cell, position) => (
                    <TableCell key={pivot.columns[position]} align="right">{show(cell)}</TableCell>
                  ))}
                  <TableCell align="right">{show(pivot.grand_total)}</TableCell>
                </TableRow>
              </TableBody>
            </Table>
          </TableContainer>
        </>
      )}
    </Box>
  );
};

export default PivotTable;
