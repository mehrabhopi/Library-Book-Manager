(function () {
    'use strict';

    const app = angular.module('libraryApp');

    app.controller('UsersController', ['UserService', 'Api', 'Notice', 'roleLabels', function (UserService, Api, Notice, roleLabels) {
        const vm = this;
        let profiles = [];
        vm.roleLabels = roleLabels;
        vm.search = '';
        vm.visible = [];
        vm.notice = Notice.take('users');

        vm.filter = function () {
            const query = (vm.search || '').trim().toLocaleLowerCase();
            vm.visible = profiles.filter(function (user) {
                return [user.display_name, user.username, roleLabels[user.role]]
                    .some((value) => value.toLocaleLowerCase().includes(query));
            });
        };

        vm.load = function () {
            vm.loading = true;
            vm.error = '';
            UserService.list().then(function (users) {
                profiles = users;
                vm.filter();
            }).catch(function (response) {
                vm.error = Api.errorMessage(response, 'Could not load user accounts.');
            }).finally(function () {
                vm.loading = false;
            });
        };

        vm.load();
    }]);

    app.controller('UserFormController', [
        '$location', '$routeParams', 'currentUser', 'UserService', 'Api', 'Notice', 'roleLabels', 'phonePattern',
        function ($location, $routeParams, currentUser, UserService, Api, Notice, roleLabels, phonePattern) {
            const vm = this;
            const userId = $routeParams.id;
            vm.isEditing = Boolean(userId);
            vm.editingSelf = String(currentUser.id) === userId;
            vm.roles = ['member', 'librarian', 'admin'].map((role) => ({ id: role, name: roleLabels[role] }));
            vm.phonePattern = phonePattern;
            vm.profile = { username: '', display_name: '', role: 'member', is_active: true, password: '', phone: '', address: '' };

            vm.load = function () {
                vm.loading = true;
                vm.loadError = '';
                UserService.get(userId).then(function (user) {
                    vm.profile = {
                        username: user.username,
                        display_name: user.display_name,
                        role: user.role,
                        is_active: user.is_active,
                        phone: user.phone || '',
                        address: user.address || '',
                        password: ''
                    };
                }).catch(function (response) {
                    vm.loadError = Api.errorMessage(response, 'Could not load this account.');
                }).finally(function () {
                    vm.loading = false;
                });
            };

            vm.save = function (form) {
                if (form.$invalid || vm.saving) {
                    return;
                }

                vm.saving = true;
                vm.error = '';
                const { password, ...profile } = vm.profile;
                if (password) {
                    profile.password = password;
                }
                if (vm.isEditing && form.phone.$pristine) {
                    delete profile.phone;
                }
                if (vm.isEditing && form.address.$pristine) {
                    delete profile.address;
                }
                const operation = vm.isEditing ? UserService.update(userId, profile) : UserService.create(profile);
                operation.then(function () {
                    Notice.set('users', vm.isEditing ? 'User account updated.' : 'User account created.');
                    $location.path('/users');
                }).catch(function (response) {
                    vm.error = Api.errorMessage(response, 'Could not save this account.');
                }).finally(function () {
                    vm.saving = false;
                });
            };

            if (vm.isEditing) {
                vm.load();
            }
        }
    ]);
}());
