// SQL Confirmation Modal component
// Shows confirmation dialog for dangerous database operations (DROP, ALTER, TRUNCATE, etc.)
'use client';

import { AlertDialog, AlertDialogContent, AlertDialogHeader, AlertDialogFooter, AlertDialogTitle, AlertDialogDescription, AlertDialogAction, AlertDialogCancel } from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { FaExclamationTriangle, FaDatabase } from 'react-icons/fa';

const SqlConfirmationModal = ({ 
  isOpen, 
  onClose, 
  onConfirm, 
  sqlQuery, 
  warningMessage, 
  operationType,
  isLoading = false 
}) => {
  if (!isOpen) return null;

  const getOperationInfo = () => {
    if (!sqlQuery) return { title: 'Confirm Database Operation', icon: '⚠️', color: 'yellow' };
    
    const sqlUpper = sqlQuery.toUpperCase();
    
    if (sqlUpper.includes('DROP TABLE')) {
      return { 
        title: 'Confirm Drop Table', 
        icon: '🗑️', 
        color: 'red',
        description: 'This will permanently delete the table and all its data. This action cannot be undone.'
      };
    }
    if (sqlUpper.includes('DROP COLUMN') || sqlUpper.includes('DROP PRIMARY KEY')) {
      return { 
        title: 'Confirm Drop Column/Key', 
        icon: '🗑️', 
        color: 'red',
        description: 'This will permanently delete the column or primary key from the table. This action cannot be undone.'
      };
    }
    if (sqlUpper.includes('TRUNCATE')) {
      return { 
        title: 'Confirm Truncate Table', 
        icon: '⚠️', 
        color: 'red',
        description: 'This will permanently delete all data from the table. This action cannot be undone.'
      };
    }
    if (sqlUpper.includes('ALTER')) {
      return { 
        title: 'Confirm Alter Table', 
        icon: '🔧', 
        color: 'yellow',
        description: 'This will modify the table structure. Make sure you understand the impact.'
      };
    }
    
    return { title: 'Confirm Database Operation', icon: '⚠️', color: 'yellow' };
  };

  const operationInfo = getOperationInfo();
  const colorClasses = {
    red: 'bg-red-500/10 text-red-400',
    yellow: 'bg-yellow-500/10 text-yellow-400'
  };

  return (
    <AlertDialog open={isOpen} onOpenChange={open => { if (!open) onClose(); }}>
      <AlertDialogContent className="max-w-2xl">
        <AlertDialogHeader>
          <div className="flex items-center gap-3">
            <span className={`flex items-center justify-center h-10 w-10 rounded-full ${colorClasses[operationInfo.color]}`}>
              <FaExclamationTriangle className="h-6 w-6" aria-hidden="true" />
            </span>
            <AlertDialogTitle className="text-xl">{operationInfo.title}</AlertDialogTitle>
          </div>
          <AlertDialogDescription className="text-gray-600 dark:text-gray-400 pt-4">
            {operationInfo.description && (
              <p className="mb-4">{operationInfo.description}</p>
            )}
            
            {/* SQL Query Preview */}
            {sqlQuery && (
              <div className="mb-4">
                <div className="flex items-center gap-2 mb-2">
                  <FaDatabase className="text-sm" />
                  <span className="text-sm font-semibold text-gray-700 dark:text-gray-300">SQL Query:</span>
                </div>
                <pre className="bg-gray-100 dark:bg-gray-800 p-3 rounded-md text-xs overflow-x-auto border border-gray-200 dark:border-gray-700">
                  <code className="text-gray-800 dark:text-gray-200">{sqlQuery}</code>
                </pre>
              </div>
            )}
            
            {/* Warning Message (Foreign Key Dependencies, etc.) */}
            {warningMessage && (
              <div className="mt-4 p-4 bg-yellow-50 dark:bg-yellow-900/20 border border-yellow-200 dark:border-yellow-800 rounded-md">
                <div className="flex items-start gap-2">
                  <FaExclamationTriangle className="text-yellow-600 dark:text-yellow-400 mt-0.5 flex-shrink-0" />
                  <div className="text-sm text-yellow-800 dark:text-yellow-300">
                    <p className="font-semibold mb-1">Warning:</p>
                    <p className="whitespace-pre-wrap">{warningMessage}</p>
                  </div>
                </div>
              </div>
            )}
            
            <p className="mt-4 text-sm font-medium text-gray-700 dark:text-gray-300">
              Are you sure you want to proceed with this operation?
            </p>
          </AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel asChild>
            <Button variant="outline" disabled={isLoading}>
              Cancel
            </Button>
          </AlertDialogCancel>
          <AlertDialogAction asChild>
            <Button 
              variant="destructive" 
              disabled={isLoading} 
              onClick={onConfirm}
              className={operationInfo.color === 'red' ? 'bg-red-600 hover:bg-red-700' : 'bg-yellow-600 hover:bg-yellow-700'}
            >
              {isLoading ? (
                <span className="flex items-center gap-2">
                  <span className="animate-spin rounded-full h-4 w-4 border-b-2 border-white inline-block"></span>
                  Processing...
                </span>
              ) : (
                'Confirm & Execute'
              )}
            </Button>
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
};

export default SqlConfirmationModal;
