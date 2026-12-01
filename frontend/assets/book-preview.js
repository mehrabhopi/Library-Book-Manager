(function () {
    'use strict';

    const guides = {
        'the hobbit|j. r. r. tolkien': [
            ['An unexpected departure', 'Bilbo values the small comforts of home. Pay attention to the distance between how he describes himself and how he acts once the habits that keep him comfortable are gone.'],
            ['Reading the journey', 'Pick a turning point and ask what helps Bilbo through it. He rarely has the greatest strength in the room. Notice when patience, attention, a riddle, or a decision to show mercy changes his options.']
        ],
        'nineteen eighty-four|george orwell': [
            ['A private thought', 'The novel places one person’s memory beside an institution that deliberately revises the public record. Read for the difference between privately suspecting something and being able to verify it with someone else.'],
            ['Language and control', 'Keep an eye on ordinary words that acquire official meanings. Consider what a person can still describe when a regime narrows the language used to talk about doubt, loyalty, and the past.']
        ],
        'to kill a mockingbird|harper lee': [
            ['A child’s point of view', 'Scout notices the rules adults follow before she fully understands where they come from. Read the gaps between what the people around her say is fair and how they treat one another.'],
            ['Inside and outside the courtroom', 'Track which accounts are treated as credible and who has the power to decide. Compare the formal rules of the trial with the informal judgments the town has already made.']
        ],
        'the left hand of darkness|ursula k. le guin': [
            ['Arriving as an outsider', 'A visitor must navigate a culture whose expectations are unfamiliar to him. As you read, distinguish what he observes from the assumptions he brings to those observations.'],
            ['More than one account', 'Notice how a report, a story, and a personal account can each reveal something different about the same world. The changes in form give the reader a chance to reconsider the visitor’s conclusions.']
        ],
        'cosmos|carl sagan': [
            ['Finding a sense of scale', 'Sagan moves between familiar human experiences and distances or times far beyond them. Notice which comparisons make a scale easier to imagine and where they reach their limits.'],
            ['Following the evidence', 'When the narrative makes a broad claim about the universe, look for the observation or measurement underneath it. The account of how we came to know something is often as interesting as the result.']
        ],
        'a brief history of time|stephen hawking': [
            ['Starting with a question', 'Pick one question that feels approachable, such as what it means for time to have a beginning. Let that question carry through the unfamiliar examples instead of trying to memorize each term on the first pass.'],
            ['Reading a model', 'Keep track of what an analogy explains and what it leaves out. When you reach a discussion of a black hole or the universe’s origin, ask which parts follow from observation and which depend on a model.']
        ],
        'the selfish gene|richard dawkins': [
            ['A different level of explanation', 'The argument describes evolution from the standpoint of inherited information. Keep the gene, the individual organism, and the population distinct as the examples move among these scales.'],
            ['Taking the title carefully', 'Treat selfishness as a metaphor for a pattern of survival, without assuming intention. Pay particular attention to cooperation: which participants benefit immediately, and what gets passed on over generations?']
        ],
        'the guns of august|barbara w. tuchman': [
            ['Decisions under pressure', 'Read the opening weeks of the First World War with an eye to what political and military leaders knew at the time. Decisions that seem predictable from hindsight can look very different as events are unfolding.'],
            ['Reading the plans', 'Follow the relationship between a military timetable and the political decisions around it. Mark the moments when a fixed plan starts governing choices its authors did not anticipate.']
        ],
        'the warmth of other suns|isabel wilkerson': [
            ['The scale of a departure', 'The book approaches the Great Migration through individual lives. Notice what a person stands to leave behind, what they expect to gain, and how much of either outcome they can know before leaving.'],
            ['After arrival', 'Track where the personal stories and the larger history clarify one another. Arrival can open new choices while leaving some inequalities and connections in place. Ask what changes immediately and what takes a generation.']
        ],
        'the diary of a young girl|anne frank': [
            ['Reading a diary', 'A diary keeps the record close to each day as it passes. Notice its attention to ordinary relationships and frustrations alongside the extraordinary restrictions imposed on Anne and those around her.'],
            ['Two kinds of knowledge', 'Separate what the young writer knows on a particular day from what you know about the period as a reader. The difference helps preserve the diary’s uncertainty and the immediacy of its voice.']
        ]
    };

    function pagesFor(book) {
        const key = `${book.title}|${book.author}`.toLowerCase();
        const guide = guides[key];
        if (guide) {
            return guide.map(([heading, text]) => ({ heading, text }));
        }
        const shelf = book.category ? `the ${book.category} section` : 'the general collection';
        const availability = book.digital && !book.total_copies
            ? { heading: 'Reading the digital edition', text: 'You can open the complete edition in the browser or save the PDF for offline reading. The source links on the record lead to the original edition and text.' }
            : { heading: 'Finding a copy', text: 'The availability on this record shows the copies that can be checked out now. Members can place a reservation from the catalog.' };
        return [
            { heading: 'Catalog record', text: `${book.title} was published in ${book.published_year}. The library files this title by ${book.author} in ${shelf}.` },
            availability
        ];
    }

    angular.module('libraryApp').controller('BookPreviewController', [
        '$routeParams', '$timeout', '$document', 'BookService', 'Api', 'currentUser',
        function ($routeParams, $timeout, $document, BookService, Api, currentUser) {
            const vm = this;
            vm.currentPage = 0;
            vm.user = currentUser;

            vm.load = function () {
                vm.loading = true;
                vm.error = '';
                BookService.get($routeParams.id).then(function (book) {
                    vm.book = book;
                    vm.pages = pagesFor(book);
                }).catch(function (response) {
                    vm.error = Api.errorMessage(response, 'Could not load this book.');
                }).finally(function () {
                    vm.loading = false;
                });
            };

            vm.turn = function (page) {
                vm.currentPage = Math.max(0, Math.min(page, vm.pages.length));
            };

            vm.showPdf = function () {
                vm.pdfOpen = true;
                $timeout(function () {
                    $document[0].getElementById('pdf-reader-heading')?.focus();
                }, 0, false);
            };

            vm.hidePdf = function () {
                vm.pdfOpen = false;
                $timeout(function () {
                    $document[0].getElementById('read-pdf')?.focus();
                }, 0, false);
            };

            vm.load();
        }
    ]);
}());
