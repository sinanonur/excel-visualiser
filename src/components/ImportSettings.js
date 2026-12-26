import React, { useEffect, useState } from 'react';
import {
  Alert,
  Box,
  Button,
  Checkbox,
  CircularProgress,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  FormControl,
  FormControlLabel,
  InputLabel,
  MenuItem,
  Select,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableRow,
  Typography
} from '@mui/material';
import axios from 'axios';
import API_BASE_URL from '../config';

const DELIMITERS = { ',': 'Comma', ';': 'Semicolon', '\t': 'Tab', '|': 'Vertical bar', none: 'None (one column)' };
const ENCODINGS = {
  'utf-8': 'UTF-8',
  cp1252: 'Western (Windows-1252)',
  cp1254: 'Turkish (Windows-1254)',
  'utf-16': 'UTF-16',
  'latin-1': 'Latin-1',
};
const DECIMALS = { point: '1,234.5 (point)', comma: '1.234,5 (comma)' };
const DATE_ORDERS = { mdy: 'Month / day / year', dmy: 'Day / month / year' };

const Choice = ({ id, label, value, found, options, onChange }) => (
  <FormControl size="small" sx={{ minWidth: 200 }}>
    <InputLabel id={`${id}-label`}>{label}</InputLabel>
    <Select labelId={`${id}-label`} label={label} value={value} onChange={(event) => onChange(event.target.value)}>
      <MenuItem value="auto">Automatic{found ? `: ${found}` : ''}</MenuItem>
      {Object.entries(options).map(([key, text]) => (
        <MenuItem key={key} value={key}>{text}</MenuItem>
      ))}
    </Select>
  </FormControl>
);

const ImportSettings = ({ open, isDelimited, onClose, onApplied }) => {
  const [preview, setPreview] = useState(null);
  const [settings, setSettings] = useState(null);
  const [error, setError] = useState('');
  const [isApplying, setIsApplying] = useState(false);

  useEffect(() => {
    if (!open) return undefined;
    let cancelled = false;
    setPreview(null);
    setSettings(null);
    setError('');
    axios.get(`${API_BASE_URL}/import-preview`)
      .then((response) => {
        if (cancelled) return;
        setPreview(response.data);
        const { found, ...chosen } = response.data.settings;
        setSettings(chosen);
      })
      .catch((problem) => {
        if (!cancelled) setError(problem.response?.data?.error || 'Could not load the first rows of the file');
      });
    return () => {
      cancelled = true;
    };
  }, [open]);

  const change = (key, value) => setSettings((previous) => ({ ...previous, [key]: value }));

  const apply = async () => {
    setIsApplying(true);
    setError('');
    try {
      const response = await axios.post(`${API_BASE_URL}/import-settings`, settings);
      onApplied(response.data);
    } catch (problem) {
      setError(problem.response?.data?.error || 'Could not read the file with these settings');
    } finally {
      setIsApplying(false);
    }
  };

  const found = preview?.settings?.found || {};
  const headerRow = settings?.header_row === 'auto' ? found.header_row : settings?.header_row;

  return (
    <Dialog open={open} onClose={onClose} maxWidth="lg" fullWidth>
      <DialogTitle>How the file is read</DialogTitle>
      <DialogContent>
        {error && <Alert severity="error" sx={{ mb: 2 }}>{error}</Alert>}
        {!settings && !error && <CircularProgress size={24} />}
        {settings && preview && (
          <>
            <Typography variant="body2" sx={{ mb: 1 }}>
              Click the row that holds the column names. Rows above it are left out.
            </Typography>
            <TableContainer sx={{ maxHeight: 320, border: 1, borderColor: 'divider', borderRadius: 1 }}>
              <Table size="small" data-testid="import-grid">
                <TableBody>
                  {preview.rows.map((row, index) => {
                    const number = index + 1;
                    const isHeader = number === headerRow;
                    return (
                      <TableRow
                        key={number}
                        hover
                        selected={isHeader}
                        onClick={() => change('header_row', number)}
                        sx={{ cursor: 'pointer', opacity: number < headerRow ? 0.45 : 1 }}
                      >
                        <TableCell sx={{ color: 'text.secondary', whiteSpace: 'nowrap', width: 90 }}>
                          <Box
                            component="button"
                            type="button"
                            aria-pressed={isHeader}
                            aria-label={`Use row ${number} as the header`}
                            sx={{ border: 0, p: 0, background: 'none', font: 'inherit', color: 'inherit', cursor: 'pointer' }}
                          >
                            {number}{isHeader ? ' Header' : ''}
                          </Box>
                        </TableCell>
                        {row.map((cell, column) => (
                          <TableCell
                            key={column}
                            sx={{ fontWeight: isHeader ? 600 : 400, whiteSpace: 'nowrap', maxWidth: 220, overflow: 'hidden', textOverflow: 'ellipsis' }}
                          >
                            {cell}
                          </TableCell>
                        ))}
                      </TableRow>
                    );
                  })}
                </TableBody>
              </Table>
            </TableContainer>
            {preview.total_rows > preview.rows.length && (
              <Typography variant="caption" color="text.secondary">
                First {preview.rows.length} of {preview.total_rows.toLocaleString()} rows
              </Typography>
            )}

            <Box sx={{ display: 'flex', flexWrap: 'wrap', columnGap: 3, mt: 1 }}>
              <FormControlLabel
                control={(
                  <Checkbox
                    checked={headerRow === 0}
                    onChange={(event) => change('header_row', event.target.checked ? 0 : 'auto')}
                  />
                )}
                label="The file has no column names"
              />
              <FormControlLabel
                control={(
                  <Checkbox
                    checked={settings.totals === 'drop'}
                    onChange={(event) => change('totals', event.target.checked ? 'drop' : 'keep')}
                  />
                )}
                label="Leave out total rows"
              />
              {!isDelimited && (
                <FormControlLabel
                  control={(
                    <Checkbox
                      checked={settings.fill_merged}
                      onChange={(event) => change('fill_merged', event.target.checked)}
                    />
                  )}
                  label="Repeat merged cells on every row"
                />
              )}
            </Box>

            <Typography variant="body2" sx={{ mt: 1.5, mb: 1.5 }}>
              Used where the values themselves leave a choice:
            </Typography>
            <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 2 }}>
              <Choice
                id="import-decimal" label="Numbers" value={settings.decimal}
                found={DECIMALS[found.decimal]} options={DECIMALS}
                onChange={(value) => change('decimal', value)}
              />
              <Choice
                id="import-dates" label="Dates" value={settings.date_order}
                found={DATE_ORDERS[found.date_order]} options={DATE_ORDERS}
                onChange={(value) => change('date_order', value)}
              />
              {isDelimited && (
                <>
                  <Choice
                    id="import-delimiter" label="Separator" value={settings.delimiter}
                    found={DELIMITERS[found.delimiter] || 'one column'} options={DELIMITERS}
                    onChange={(value) => change('delimiter', value)}
                  />
                  <Choice
                    id="import-encoding" label="Encoding" value={settings.encoding}
                    found={ENCODINGS[found.encoding]} options={ENCODINGS}
                    onChange={(value) => change('encoding', value)}
                  />
                </>
              )}
            </Box>
            <Typography variant="caption" color="text.secondary" component="p" sx={{ mt: 2, mb: 0 }}>
              Reading the file again clears the filters and expanded columns.
            </Typography>
          </>
        )}
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>Cancel</Button>
        <Button variant="contained" onClick={apply} disabled={!settings || isApplying}>
          {isApplying ? 'Reading…' : 'Read again'}
        </Button>
      </DialogActions>
    </Dialog>
  );
};

export default ImportSettings;
