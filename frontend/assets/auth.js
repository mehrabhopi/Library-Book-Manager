(function () {
    'use strict';

    const app = angular.module('libraryApp');

    app.controller('LoginController', [
        '$location', 'currentUser', 'SessionService', 'Api',
        function ($location, currentUser, SessionService, Api) {
            const vm = this;
            vm.credentials = { username: '', password: '' };

            if (currentUser) {
                $location.path('/books').replace();
                return;
            }

            vm.submit = function (form) {
                if (form.$invalid || vm.saving) {
                    return;
                }

                vm.saving = true;
                vm.error = '';
                SessionService.signIn(vm.credentials).then(function () {
                    $location.path(SessionService.takeDestination() || '/books').search({}).replace();
                }).catch(function (response) {
                    vm.error = Api.errorMessage(response, 'Could not sign in. Please try again.');
                }).finally(function () {
                    vm.saving = false;
                });
            };
        }
    ]);

    app.controller('JoinController', [
        '$location', 'currentUser', 'SessionService', 'BookService', 'Api', 'Notice', 'phonePattern',
        function ($location, currentUser, SessionService, BookService, Api, Notice, phonePattern) {
            const vm = this;
            const requested = $location.search().book;
            const bookId = typeof requested === 'string' && /^[1-9]\d*$/.test(requested) ? Number(requested) : null;
            vm.hasBookRequest = requested !== undefined;
            vm.profile = { display_name: '', phone: '', address: '', username: '', password: '' };
            vm.phonePattern = phonePattern;

            if (currentUser) {
                $location.path(Number.isSafeInteger(bookId) ? '/books/' + bookId : '/books').search({}).replace();
                return;
            }

            vm.loadBook = function () {
                if (!Number.isSafeInteger(bookId)) {
                    vm.bookError = 'This book link is invalid. Choose a book from the catalog.';
                    return;
                }

                vm.loading = true;
                vm.bookError = '';
                vm.retryBook = false;
                BookService.get(bookId).then(function (book) {
                    vm.book = book;
                    if (book.available_copies < 1) {
                        vm.bookError = 'No copy is currently available for a new borrower.';
                    }
                }).catch(function (response) {
                    vm.bookError = Api.errorMessage(response, 'Could not load the requested book.');
                    vm.retryBook = response.status !== 404;
                }).finally(function () {
                    vm.loading = false;
                });
            };

            vm.submit = function (form) {
                if (form.$invalid || vm.saving || (vm.hasBookRequest && (!vm.book || vm.bookError))) {
                    return;
                }

                vm.saving = true;
                vm.error = '';
                const profile = vm.hasBookRequest ? { ...vm.profile, book_id: bookId } : vm.profile;
                SessionService.register(profile).then(function ({ loan }) {
                    SessionService.takeDestination();
                    if (loan) {
                        Notice.set('loans', 'Member account created and book borrowed.');
                    } else {
                        Notice.set('catalog', 'Member account created.');
                    }
                    $location.path(loan ? '/loans' : '/books').search({}).replace();
                }).catch(function (response) {
                    vm.error = Api.errorMessage(response, 'Could not create your account. Please try again.');
                }).finally(function () {
                    vm.saving = false;
                });
            };

            if (vm.hasBookRequest) {
                vm.loadBook();
            }
        }
    ]);

    app.controller('AccountController', [
        'currentUser', 'SessionService', 'Api', 'roleLabels',
        function (currentUser, SessionService, Api, roleLabels) {
            const vm = this;
            vm.user = currentUser;
            vm.roleLabel = roleLabels[currentUser.role];
            vm.passwords = {};

            vm.submit = function (form) {
                if (form.$invalid || vm.saving || vm.passwords.new_password !== vm.passwords.confirm) {
                    return;
                }

                vm.saving = true;
                vm.error = '';
                vm.notice = '';
                SessionService.changePassword({
                    current_password: vm.passwords.current_password,
                    new_password: vm.passwords.new_password
                }).then(function () {
                    vm.passwords = {};
                    form.$setPristine();
                    form.$setUntouched();
                    vm.notice = 'Password changed.';
                }).catch(function (response) {
                    vm.error = Api.errorMessage(response, 'Could not change the password.');
                }).finally(function () {
                    vm.saving = false;
                });
            };
        }
    ]);
}());
