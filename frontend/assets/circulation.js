(function () {
    'use strict';

    const app = angular.module('libraryApp');
    const loanStatus = { active: 'On loan', overdue: 'Overdue', returned: 'Returned' };
    const holdStatus = { waiting: 'Waiting', ready: 'Ready', fulfilled: 'Fulfilled', cancelled: 'Cancelled' };

    function attachLedger(vm, options, Api) {
        let records = [];
        vm.tabs = options.tabs;
        vm.activeTab = vm.tabs[0].id;
        vm.rows = [];

        vm.selectTab = function (tab) {
            vm.activeTab = tab.id;
            vm.rows = records.filter(tab.matches);
            vm.emptyMessage = tab.empty;
        };

        vm.load = function () {
            vm.loading = true;
            vm.error = '';
            return options.fetch().then(function (rows) {
                records = rows;
                vm.selectTab(vm.tabs.find((tab) => tab.id === vm.activeTab));
            }).catch(function (response) {
                vm.error = Api.errorMessage(response, 'Could not load ' + options.subject + '.');
            }).finally(function () {
                vm.loading = false;
            });
        };

        vm.openDialog = function (row) {
            vm.notice = '';
            vm.dialog = { row: row };
        };

        vm.closeDialog = function () {
            if (vm.dialog && !vm.dialog.pending) {
                vm.dialog = null;
            }
        };

        vm.confirmAction = function () {
            const dialog = vm.dialog;
            if (!dialog || dialog.pending) {
                return;
            }

            dialog.pending = true;
            dialog.error = '';
            options.perform(dialog.row.id).then(function () {
                vm.dialog = null;
                vm.notice = options.notice;
                vm.load();
            }).catch(function (response) {
                dialog.error = Api.errorMessage(response, options.actionError);
                dialog.pending = false;
            });
        };

        vm.load();
    }

    app.controller('LoansController', [
        'currentUser', 'SessionService', 'CirculationService', 'Api', 'Notice',
        function (currentUser, SessionService, CirculationService, Api, Notice) {
            const vm = this;
            vm.isStaff = SessionService.isStaff(currentUser);
            vm.notice = Notice.take('loans');
            vm.statusLabel = loanStatus;
            vm.canReturn = (loan) => vm.isStaff && loan.status !== 'returned';
            const open = (loan) => loan.status !== 'returned';

            attachLedger(vm, {
                subject: 'loans',
                fetch: CirculationService.loans,
                perform: CirculationService.returnLoan,
                notice: 'Loan marked as returned.',
                actionError: 'Could not return the loan.',
                tabs: [
                    { id: 'open', label: 'Open loans', empty: 'There are no open loans.', matches: open },
                    { id: 'overdue', label: 'Overdue', empty: 'There are no overdue loans.', matches: (loan) => loan.status === 'overdue' },
                    { id: 'returned', label: 'History', empty: 'There are no returned loans yet.', matches: (loan) => loan.status === 'returned' }
                ]
            }, Api);
        }
    ]);

    app.controller('ReservationsController', [
        'currentUser', 'SessionService', 'CirculationService', 'Api',
        function (currentUser, SessionService, CirculationService, Api) {
            const vm = this;
            const open = (hold) => hold.status === 'waiting' || hold.status === 'ready';
            vm.isStaff = SessionService.isStaff(currentUser);
            vm.statusLabel = holdStatus;
            vm.canCancel = open;

            attachLedger(vm, {
                subject: 'reservations',
                fetch: CirculationService.reservations,
                perform: CirculationService.cancel,
                notice: 'Reservation cancelled.',
                actionError: 'Could not cancel the reservation.',
                tabs: [
                    { id: 'open', label: 'Open reservations', empty: 'There are no open reservations.', matches: open },
                    { id: 'history', label: 'History', empty: 'There are no completed reservations yet.', matches: (hold) => !open(hold) }
                ]
            }, Api);
        }
    ]);
}());
