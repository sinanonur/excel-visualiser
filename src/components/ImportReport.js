import React, { useState } from 'react';
import { Alert, Box, Button, Typography } from '@mui/material';

const MAX_SHOWN = 3;

/**
 * What the importer changed or was unsure about. Doubts are always visible;
 * routine changes are one click away.
 */
const ImportReport = ({ report, onOpenSettings }) => {
  const [open, setOpen] = useState(false);
  const decisions = report?.decisions || [];
  if (decisions.length === 0) return null;

  const checks = decisions.filter((item) => item.level === 'check');
  const infos = decisions.filter((item) => item.level !== 'check');
  const shownChecks = open ? checks : checks.slice(0, MAX_SHOWN);
  const hidden = infos.length + checks.length - shownChecks.length;

  return (
    <Alert
      severity={checks.length ? 'warning' : 'info'}
      sx={{ mx: 3, mt: 1.5, py: 0, '& .MuiAlert-message': { flexGrow: 1 } }}
      data-testid="import-report"
      action={(
        <Button color="inherit" size="small" onClick={onOpenSettings}>
          Change how it is read
        </Button>
      )}
    >
      {checks.length > 0 && (
        <Typography variant="body2" sx={{ fontWeight: 600 }}>Please check how the file was read</Typography>
      )}
      {shownChecks.map((item) => (
        <Typography key={item.message} variant="body2">{item.message}</Typography>
      ))}
      {open && infos.map((item) => (
        <Typography key={item.message} variant="body2" color="text.secondary">{item.message}</Typography>
      ))}
      {(hidden > 0 || open) && (
        <Box
          component="button"
          type="button"
          onClick={() => setOpen(!open)}
          sx={{ border: 0, p: 0, background: 'none', color: 'primary.main', cursor: 'pointer', font: 'inherit', textDecoration: 'underline' }}
        >
          {open ? 'Show less' : `${hidden} ${hidden === 1 ? 'change' : 'changes'} made while reading the file`}
        </Box>
      )}
    </Alert>
  );
};

export default ImportReport;
